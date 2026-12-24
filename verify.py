"""Offline replay only. No calls to the model. Run in an isolated Linux environment."""
from rtl_eval import check, dataset, OUT, BASE, load, save, ThreadPoolExecutor, Counter,hashlib
from mini_api import messages0,extract,MODEL,REPAIR
from rtl_eval import SUMMARY
import json,datetime,csv
def verify(item):
    key,t=item
    wd=OUT/key
    row=load(wd/'selection.json')
    assert row['task_id']==key
    a=[];codes=[];ids=[];expected=messages0(t)
    for index in range(row['calls']):
        path=wd/str(index)
        req=load(path/'request.json')
        reply=load(path/'reply.json')
        assert req['model']==MODEL and req['temperature']==0 and req['n']==1
        assert req['messages']==expected and req['max_tokens']==2048
        assert reply['model']=='gpt-4o-mini-2024-07-18'
        assert len(req['messages'])==2*index+2
        assert reply['code']==extract(reply['raw'])
        ids.append(reply['id'])
        c=reply['code'];codes.append(c)
        stored=load(path/'evaluation.json')
        assert stored['sha256']==hashlib.sha256(c.encode()).hexdigest()
        repeated=check(t,c)
        for f in ['compile','simulation','strict_sim','synthesis','samples','mismatches','stage']:
            assert repeated[f]==stored[f],(key,index,f,repeated[f],stored[f])
        a.append(repeated)
        if index<row['calls']-1:
            assert not repeated['synthesis']
            stage=repeated['stage']
            feedback=f'Stage: {stage}\nSummary: {SUMMARY[stage]}'
            expected.extend([{'role':'assistant','content':c or 'No valid previous solution was produced.'},
                             {'role':'user','content':REPAIR.format(stage=stage,feedback=feedback)}])
    assert 1<=len(a)<=6
    if len(a)<6 and not a[-1]['synthesis']:
        assert len(a)==2 and codes[0]==codes[1] and len(codes[0])>0
    if len(a)>=3:assert codes[0]!=codes[1] or not codes[0]
    assert row['stop']==('synthesis_pass' if a[-1]['synthesis'] else 'identical_first_repair' if len(a)<6 else 'repair_limit')
    passed=[i for i,v in enumerate(a) if v['compile']]
    version=max(passed) if passed else len(a)-1
    assert row['chosen_index']==version
    firstfix=min(len(a)-1,1)
    if not a[firstfix]['compile'] and a[0]['compile']:firstfix=0
    assert row['one_index']==firstfix
    for cap,name in enumerate(['initial','one','two','three','four','final']):
        prefix=a[:cap+1]
        selected=max((i for i,e in enumerate(prefix) if e['compile']),default=len(prefix)-1)
        for f in ['compile','simulation','strict_sim','synthesis']:
            assert row[name+'_'+f]==prefix[selected][f]
    for stage,i in [('initial',0),('one',firstfix),('last',len(a)-1),('final',version)]:
        for f in ['compile','simulation','strict_sim','synthesis']:
            assert row[stage+'_'+f]==a[i][f]
    return ids,row
if __name__=='__main__':
    tasks=dataset()
    with ThreadPoolExecutor(6) as pool: results=list(pool.map(verify,tasks.items()))
    ids=[i for ii,_ in results for i in ii]
    totals={k:sum(r[k] for _,r in results) for k in results[0][1] if k not in ('task_id','stop','chosen_index','one_index') and not k.startswith('stage_')}
    report=load(BASE/'summary.json')
    assert all(v==report[k] for k,v in totals.items())
    assert len(ids)==len(set(ids))==report['calls']
    early={}
    if (BASE/'rtl_results_2.csv').exists():
        with open('rtl_results_2.csv',newline='') as f:
            early={r['task_id']:r for r in csv.DictReader(f)}
        assert early.keys()==tasks.keys()
        for _,row in results:
            prev=early[row['task_id']]
            assert int(prev['calls'])==min(3,row['calls'])
            if prev['stop']!='repair_limit':assert int(prev['calls'])==row['calls']
            for k in ['compile','simulation','strict_sim','synthesis']:
                assert int(prev['final_'+k])==row['two_'+k]
        assert sum(int(r['calls']) for r in early.values())==285
    stats={'tasks':len(results),'responses':len(ids),'replay_mismatches':0,'verified_totals':totals}
    stats.update(two_round_records_matched=len(early),verified_feedback_chains=len(results))
    save(BASE/'offline_check.json',stats)
    print(stats)
