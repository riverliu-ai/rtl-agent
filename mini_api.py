"""Single-run model client. Secrets only in memory, never CLI, files, or evaluation processes."""
import concurrent.futures as futures
import datetime, getpass, hashlib, json, os, re, subprocess, sys, threading, time
from pathlib import Path
BASE = Path(__file__).resolve().parent
os.chdir(BASE)
OUT=BASE/'measure'
MODEL='gpt-4o-mini'
SYSTEM=('You are an expert RTL engineer. Implement exactly one synthesizable SystemVerilog module named '
        'top_module. Preserve every specified port name, direction and width. Output code only.')
REPAIR=('The previous top_module failed at the {stage} stage.\n\n'
        'Read the tool diagnostic below. Identify the smallest root-cause fix. Preserve the requested interface and behavior. '
        'Return a complete corrected top_module as synthesizable SystemVerilog code only.\n\nTool diagnostic:\n{feedback}\n')
def dataset():
    def read(f,sha):
        b=Path(f+'.jsonl').read_bytes()
        assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\x00'+b).hexdigest()==sha
        return {r['task_id']:r for r in map(json.loads,b.splitlines())}
    q=read('VerilogEval_Human','59c1bda03f8d0a4f490fce630923fdfab9c918f4')
    ds=read('VerilogDescription_Human','541ca2757a74150ffcf1bd6f49e46dc2b765e1bf')
    assert len(q)==156 and q.keys()==ds.keys()
    for key,d in q.items():
        assert re.fullmatch('[A-Za-z0-9_]+',key)
        d['question']='// '+ds[key]['detail_description']+'\n\n'+d['prompt']
    return q

def messages0(t):
    return [{'role':'system','content':SYSTEM},{'role':'user','content':t['question']}]
def save(p,obj):
    a=p.with_suffix('.part')
    a.write_text(json.dumps(obj,ensure_ascii=False,indent=2))
    a.replace(p)
def load(p): return json.loads(p.read_text())
def extract(t):
    fence=re.search(r'\x60{3}(?:systemverilog|verilog|sv)?\s*(.*?)\x60{3}', t, re.S|re.I)
    if fence: t=fence.group(1)
    m=re.search(r'\bmodule\s+top_module\b.*?\bendmodule\b',t,re.S)
    return m.group(0).strip()+'\n' if m else ''
def info(s):
    print(s,flush=True)
class API:
    def __init__(self):
        self.secret=os.environ.pop('OPENAI_API_KEY',None) or getpass.getpass('API key (hidden): ').strip()
        if not re.fullmatch('sk-[A-Za-z0-9_-]+',self.secret): raise SystemExit('Unrecognized credential format')
        self.stop=threading.Event()
        self.lock=threading.Lock()
        self.calls=sum(1 for _ in OUT.glob('*/*/reply.json'))
    def ask(self,task,r,msg):
        work=OUT/task/str(r)
        work.mkdir(exist_ok=True,parents=True)
        request=work/'request.json'
        payload={'model':MODEL,'n':1,'temperature':0,'max_tokens':2048,'messages':msg,'store':False}
        response=work/'reply.json'
        if response.exists():
            if load(request)!=payload: raise ValueError("Mismatch in saved prompt: "+task)
            return load(response)['code']
        # The original five-round extension reused rounds 0–2. A clean run
        # may generate them only when explicitly requested on the command line.
        if r < 0 or r > 5 or (r < 3 and '--from-scratch' not in sys.argv):
            raise RuntimeError('Expected cached v0-v2. For a new paid run use --from-scratch.')
        save(request,payload)
        if len(request.read_bytes())>90000: raise RuntimeError('Unexpected request size')
        for i in range(4):
            if self.stop.is_set(): raise RuntimeError('Stopped')
            args=['curl','--disable','-sS','--max-time','98','--connect-timeout','18','-w','\n%{http_code}',
                  '-H','Content-Type: application/json','-H','@-','--data-binary','@'+str(request),
                  'https://api.openai.com/v1/chat/completions']
            p=subprocess.run(args,input=('Authorization: Bearer '+self.secret+'\n').encode(),capture_output=True)
            raw,_,http=p.stdout.rpartition(b'\n')
            status=int(http) if http.isdigit() else 0
            try: data=json.loads(raw)
            except ValueError: data={}
            if status==200 and 'choices' in data:
                if not re.fullmatch('gpt-4o-mini(?:-[0-9-]+)?',data.get('model','')): raise RuntimeError('Unexpected model')
                if data['model']!='gpt-4o-mini-2024-07-18':
                    self.stop.set()
                    raise RuntimeError('Different model snapshot')
                ans=data['choices'][0]; text=ans['message']['content'] or ''
                rec={'id':data['id'],'created':data['created'],'model':data['model'],'finish':ans['finish_reason'],
                     'usage':data['usage'],'raw':text,'code':extract(text)}
                save(response,rec)
                with self.lock:
                    self.calls+=1
                    if self.calls==1 or self.calls%20==0: info(f"calls={self.calls} model={rec['model']} at {task} v{r}")
                return rec['code']
            ec=(data.get('error') or {}).get('code') if isinstance(data.get('error'),dict) else None
            safe=ec if ec in ('invalid_api_key','insufficient_quota','rate_limit_exceeded','model_not_found','account_deactivated','credit_balance_exhausted','unsupported_country_region_territory','invalid_request_error','unsupported_parameter','invalid_project','permission_denied','unsupported_value','invalid_organization','billing_hard_limit_reached') else 'unspecified'
            if (status in (0,500,502,503,504) or (status==429 and ec=='rate_limit_exceeded')) and i<3:
                time.sleep(2**(i+1)); continue
            self.stop.set()
            raise RuntimeError(f"API stopped: HTTP {status} {safe} curl={p.returncode} task={task} v{r}")
def generate_first(api,items):
    def gen(k): return api.ask(k,0,messages0(items[k]))
    first=next(iter(items))
    code=gen(first)
    info(f'First completion: {first}, parsed {len(code)} characters.')
    if not code: raise RuntimeError("First response missing module; inspect before running")
    with futures.ThreadPoolExecutor(10) as pool: list(pool.map(gen,list(items)[1:]))
    info('All initial responses stored.')
if __name__=='__main__':
    tasks=dataset()
    api=API()
    generate_first(api,tasks)
    if '--interactive' in sys.argv:
        if input('Ready for verified evaluations? [GO] ').strip()=='GO':
            import rtl_eval
            rtl_eval.run(api,tasks)
