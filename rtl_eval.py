"""Evaluate a single trajectory per task. Only compilation history selects the rollback target."""
from mini_api import BASE,OUT,MODEL,REPAIR,messages0,save,load,dataset,info,API
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
import re,os,shutil,tempfile,subprocess,sys,json,signal,csv,time,hashlib
from collections import Counter

LOCAL=BASE/'local'/'usr'
LIB=LOCAL/'lib/x86_64-linux-gnu/ivl'
BINS=LOCAL/'bin'
ENV={'PATH':str(BINS)+':'+os.environ['PATH'],'LANG':'C','LC_ALL':'C'}
IV=['iverilog']+(['-B',str(LIB)] if LIB.is_dir() else [])+['-Wall','-Winfloop','-Wno-timescale','-g2012','-s','tb','-o','run.vvp','dut.sv','tb.sv']
VV=['vvp']+(['-M',str(LIB)] if LIB.is_dir() else [])+['-n','run.vvp','-none']
YS=['yosys','-Q','-T','-q','-p','read_verilog -sv dut.sv; hierarchy -check -top top_module; proc; opt; memory; opt; synth -top top_module; check -assert; stat']
MISMATCH=re.compile(r'^Mismatches:\s*(\d+)\s+in\s+(\d+)\s+samples',re.M)
def execute(cmd,wd,timeout):
    bindir=['prlimit','--as=1073741824','--fsize=8388608','--cpu='+str(timeout),'--core=0','--'] if shutil.which('prlimit') else []
    with open(wd/'out','wb') as o, open(wd/'err','wb') as e:
        p=subprocess.Popen(bindir+cmd,stdout=o,stderr=e,cwd=wd,env={**ENV,'TMPDIR':str(wd),'HOME':str(wd)},start_new_session=True)
        try: rc=p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait()
            return -1,'','stage timeout'
    out=(wd/'out').read_text(errors='replace')[-7000:]
    err=(wd/'err').read_text(errors='replace')[-4000:]
    if 'not found' in err and any(k in err for k in ('ivlpp:', 'ivl:', 'yosys-abc:', 'system.vpi:')):
        raise RuntimeError(err[:300])
    return rc,out,err

def unsafe(code):
    stripped=re.sub(r'/\*.*?\*/|//[^\n]*','',code,flags=re.S)
    stripped=re.sub(r'\$(?:clog2|bits|signed|unsigned|countones|onehot0?|isunknown|log2|rtoi|itor|ceil|floor|pow|size|high|low|left|right|increment|dimensions)\b','',stripped)
    return re.search(r'\x60|\$|\\|\b(?:import|export|bind|reference_module|tb|DPI|force|release)\b',stripped) is not None
def check(t,code,ys=True,calibrate=False):
    result={'compile':False,'simulation':False,'strict_sim':False,'synthesis':False,
            'stage':'generation','samples':0,'mismatches':None,'compile_stderr':'','simulation_log':'','synthesis_log':''}
    if not code: return result
    if not calibrate and unsafe(code):
        result.update(stage='restricted',compile_stderr='Use synthesizable local RTL only; no directives, testbench or external calls.')
        return result
    with tempfile.TemporaryDirectory(prefix='dut-') as tmp:
        wd=Path(tmp)
        (wd/'dut.sv').write_text(code)
        (wd/'tb.sv').write_text(t['test'])
        c,o,e=execute(IV,wd,20)
        result.update(compile=(c==0),compile_stderr=e,stage='compile',compile_rc=c)
        if c: return result
        c,o,err=execute(VV,wd,12)
        m=MISMATCH.findall(o)
        result.update(stage='simulation',simulation_log=o+err,simulation_rc=c)
        if m:
            n,N=map(int,m[-1])
            result.update(samples=N,mismatches=n,simulation=(n==0 and N>0 and c==0),
                          strict_sim=(n==0 and N>0 and c==0 and not e.strip() and not err.strip()))
        if not ys or not result['simulation']:return result
        c,o,e=execute(YS,wd,40)
        result.update(stage='synthesis' if c else 'pass',synthesis=(c==0),synthesis_log=o+e,synthesis_rc=c)
        if c and any(k in (o+e) for k in ('Can\'t open ABC','Can\'t open input file','Failed to execute ABC','command not found','No such file or directory')): raise RuntimeError((o+e)[-450:])
        return result
def calibrate(tasks):
    def one(t):
        key,d=t
        c=d['prompt']+d['canonical_solution']
        return key,check(d,c,ys=(key in ('gatesv','mux2to1v','dff8ar')),calibrate=True)
    with ThreadPoolExecutor(6) as pool: rows=dict(pool.map(one,tasks.items()))
    save(BASE/'check_reference.json',rows)
    for f in ['compile','simulation','strict_sim','synthesis']: info((f,sum(r[f] for r in rows.values())))
    for k,v in list((k,x) for k,x in rows.items() if not x['simulation'] or (k in ('gatesv','mux2to1v','dff8ar') and not x['synthesis']))[:4]:
        info((k,v['compile_stderr'][-380:],v['simulation_log'][-330:],v['synthesis_log'][-300:]))
    k='mux2to1v'
    negative=check(tasks[k],tasks[k]['prompt']+' assign out = 2\'b00; endmodule\n',ys=False)
    info(('negative',negative['compile'],negative['simulation'],negative['mismatches'],negative['samples']))
    assert negative['compile'] and not negative['simulation'] and negative['mismatches']>0
    assert all(r['simulation'] for r in rows.values())
    assert all(rows[k]['synthesis'] for k in ('gatesv','mux2to1v','dff8ar'))
if __name__=='__main__' and '--check' in sys.argv:calibrate(dataset())

SUMMARY={'generation':'Model response did not contain top_module','compile':'Icarus compile/elaboration failed',
         'simulation':'Icarus simulation failed or reported mismatches','synthesis':'Yosys synthesis/check failed',
         'restricted':'Use only self-contained synthesizable RTL.'}
def pick(ev):
    return next((i for i in reversed(range(len(ev))) if ev[i]['compile']),len(ev)-1)
def simulate(key,t,r,code):
    work=OUT/key/str(r)
    f=work/'evaluation.json'
    if f.exists():return load(f)
    ev=check(t,code)
    ev['sha256']=hashlib.sha256(code.encode()).hexdigest()
    save(f,ev)
    return ev
def one(api,key,t):
    msg=messages0(t);ev=[];codes=[]
    for r in range(6):
        code=api.ask(key,r,msg)
        v=simulate(key,t,r,code)
        ev.append(v);codes.append(code)
        if v['synthesis']:stop='synthesis_pass';break
        if r==1 and code and code==codes[0]:stop='identical_first_repair';break
        if r==5:stop='repair_limit';break
        stage=v['stage']
        feedback=f'Stage: {stage}\nSummary: {SUMMARY[stage]}'
        msg.extend([{'role':'assistant','content':code or 'No valid previous solution was produced.'},
                    {'role':'user','content':REPAIR.format(stage=stage,feedback=feedback)}])
    f=pick(ev)
    a=pick(ev[:2])
    row={'task_id':key,'calls':len(ev),'stop':stop,'one_index':a,'chosen_index':f,'rollback':int(f!=r)}
    for name,i in (('initial',0),('one',a),('two',pick(ev[:3])),('three',pick(ev[:4])),('four',pick(ev[:5])),('last',r),('final',f)):
        for k in ('compile','simulation','strict_sim','synthesis'):
            row[name+'_'+k]=int(ev[i][k])
    for i,x in enumerate(ev):row['stage_'+str(i)]=x['stage']
    save(OUT/key/'selection.json',row)
    return row
def run(api,tasks):
    with ThreadPoolExecutor(16) as pool:
        jobs=[pool.submit(one,api,k,v) for k,v in tasks.items()]
        for i,r in enumerate(as_completed(jobs),start=1):
            r.result()
            if i%25==0:info(f'Completed trajectories {i}/156; calls {api.calls}')
    report(tasks)
def report(tasks):
    rows=[load(OUT/k/'selection.json') for k in tasks]
    assert len(rows)==156
    with open('rtl_results.csv','w',newline='') as fo:
        w=csv.DictWriter(fo,fieldnames=[k for k in rows[0] if not k.startswith('stage_')]+['stage_'+str(r) for r in range(6)])
        w.writeheader();w.writerows(rows)
    rep=[load(x) for x in OUT.glob('*/*/reply.json')]
    pt=sum(d['usage']['prompt_tokens'] for d in rep); ct=sum(d['usage']['completion_tokens'] for d in rep)
    cache=sum(d['usage']['prompt_tokens_details'].get('cached_tokens',0) for d in rep)
    assert sum(t['calls'] for t in rows)==len(rep)==len(set(d['id'] for d in rep))
    totals={f:sum(x[f] for x in rows) for f in rows[0] if f not in ['task_id','stop','one_index','chosen_index'] and not f.startswith('stage_')}
    totals.update(tasks=len(rows),early_stop=sum(x['stop']=='identical_first_repair' for x in rows),
                 gains=[x['task_id'] for x in rows if x['final_simulation']>x['initial_simulation']],
                 losses=[x['task_id'] for x in rows if x['final_simulation']<x['initial_simulation']],
                 versions=dict(Counter(d['model'] for d in rep)),prompt_tokens=pt,cached_tokens=cache,completion_tokens=ct,
                 estimate_usd=round((pt*0.15-cache*.075+ct*.60)*1e-6,6))
    if (BASE/'summary_2.json').exists():
        prev=load(BASE/'summary_2.json')
        for field in ('compile','simulation','strict_sim','synthesis'):
            assert totals['two_'+field]==prev['final_'+field]
        totals['new_calls']=len(rep)-prev['calls']
        totals['delta_usd']=round(totals['estimate_usd']-prev['estimate_usd'],6)
    else:
        totals['new_calls']=sum(max(0,row['calls']-3) for row in rows)
    totals['gains_vs_2']=[x['task_id'] for x in rows if x['final_strict_sim']>x['two_strict_sim']]
    totals['losses_vs_2']=[x['task_id'] for x in rows if x['final_strict_sim']<x['two_strict_sim']]
    save(BASE/'summary.json',totals)
    info(totals)
if __name__=='__main__' and '--report' in sys.argv:report(dataset())
if __name__=='__main__' and '--resume' in sys.argv:run(API(),dataset())
if __name__=='__main__' and '--initial' in sys.argv:
    tasks=dataset()
    def initial(k):
        file=OUT/k/'0/reply.json'
        if file.exists():return simulate(k,tasks[k],0,load(file)['code'])
    with ThreadPoolExecutor(6) as pool: res=[x for x in pool.map(initial,tasks) if x]
    info(Counter(x['stage'] for x in res))
    info((sum(x['simulation'] for x in res),sum(x['strict_sim'] for x in res)))
