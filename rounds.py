"""Collect cumulative outcomes from one set of traces. Never calls a model."""
from rtl_eval import BASE,OUT,load,save,dataset,pick,Counter,csv
def collect():
    tasks=dataset()
    totals=load(BASE/'summary.json')
    versions={k:[load(p) for p in sorted((OUT/k).glob('*/evaluation.json'))] for k in tasks}
    metrics=('compile','simulation','strict_sim','synthesis')
    report=[]
    for r,title in enumerate(['initial','one','two','three','four','final']):
        chosen={}
        rows={}
        for key,h in versions.items():
            part=h[:r+1]
            index=pick(part)
            chosen[key]=index
            rows[key]=h[index]
            assert all(int(rows[key][m])==load(OUT/key/'selection.json')[title+'_'+m] for m in metrics)
        accepted={k for k in tasks if rows[k]['strict_sim']}
        added=sum(len(h)>r for h in versions.values())
        calls=sum(min(r+1,len(h)) for h in versions.values())
        repeated=sum(1 for h in versions.values() if r and len(h)>r and h[r]['sha256'] in {a['sha256'] for a in h[:r]})
        tab={'round':r,'calls':calls,'round_calls':added,'same_code_as_earlier_in_task':repeated,
             'rollback':sorted(k for k,i in chosen.items() if i!=min(len(versions[k])-1,r)),
             'gained_from_previous':sorted(accepted-last) if r else [],
             'lost_from_previous':sorted(last-accepted) if r else []}
        for m in metrics:tab[m]=sum(int(v[m]) for v in rows.values())
        tab['strict_pct']=round(tab['strict_sim']/len(tasks)*100,2)
        last=accepted
        assert tab['strict_sim']==totals[title+'_strict_sim']
        print(tab)
        report.append(tab)
    assert report[-1]['calls']==totals['calls']
    save(BASE/'rounds.json',report)
    with open(BASE/'rounds.csv','w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=report[0].keys())
        w.writeheader()
        for row in report:w.writerow({k:';'.join(v) if type(v)==list else v for k,v in row.items()})
if __name__=='__main__':collect()
