"""Compare certified, paired wire/CPU in actual request order. Report common costs separately."""
import collections
import csv
import json
import statistics
import sys
from replay import HERE,METHODS

def load(full):
    files=['costs.csv'] + (['costs-259-540.csv','costs-540-706.csv','costs-706-834.csv','costs-834-941.csv'] if full else [])
    d=collections.defaultdict(dict)
    for f in files:
        for r in csv.DictReader((HERE/f).open()):
            i=int(r['index']);p=r['policy']
            assert p not in d[i]
            d[i][p]=r
    assert sorted(d)==list(range(1,941 if full else 259))
    assert all(set(x)==set(METHODS)|{'history','threshold','strong-threshold','incremental-exact'} for x in d.values())
    return dict(sorted(d.items()))

def best_rule(train,arms,denoms):
    # An offline fit; ties prefer the previously frozen density denominator.
    def obj(arm,den):return sum(int(x[('boundary' if use_boundary(x,den) else arm)]['wire']) for x in train)
    _,_,arm,d=min((obj(arm,den),abs(den-512),arm,den) for arm in arms for den in denoms)
    return arm,d

def use_boundary(x,d):return int(x['history']['q'])*d<=int(x['history']['n'])

def run(full=True):
    d=load(full)
    flat=HERE/'flat.csv'
    if flat.exists():
        with flat.open() as f:
            pending={int(r['index']):r for r in csv.DictReader(f) if r.get('cold_packet_bytes')}
        if all(i in pending for i in d):
            for i,x in d.items():
                r=pending[i]
                assert int(r['wire'])==int(x['incremental-exact']['wire'])
                x['incremental-exact-flat']=dict(x['incremental-exact'],online_cpu_ms=float(r['online_cpu_ms']))
    empty=json.loads((HERE/'empty.json').read_text())
    update={int(r['index']):float(r['update_ms']) for r in csv.DictReader((HERE/'update-cpu.csv').open())}
    def add_rule(label,rule):
        arm,den=rule
        for x in d.values():
            s=dict(x['boundary'] if use_boundary(x,den) else x[arm])
            s['online_cpu_ms']=float(s['online_cpu_ms'])+float(x['threshold']['planner_ms'])
            x[label]=s
    options=[m for m in METHODS if m!='boundary']
    train=best_rule([x for i,x in d.items() if i<=258],options,(32,64,128,256,512,1024))
    add_rule('first-hour-fit',train)
    hindsight=best_rule(d.values(),options,[int(x['history']['n'])//int(x['history']['q'])+offset for x in d.values() for offset in (0,1)])
    add_rule('same-trace-optimistic',hindsight)
    def group(indices, includes_empty):
        rows=[d[i] for i in indices]; count=len(rows)+int(includes_empty)
        common=sum(float(x['history']['common_source_ms'])+float(x['history']['common_roster_ms']) for x in rows)+sum(update[i] for i in indices)
        if includes_empty:common+=empty['common_cpu_ms']+update[0]
        policies={}
        for p in rows[0]:
            wire=sum(int(x[p]['wire']) for x in rows)+(empty['bytes'] if includes_empty else 0)
            cpu=common+sum(float(x[p]['online_cpu_ms']) for x in rows)
            policies[p]=dict(bytes=wire,total_cpu_ms=cpu,ms_per_job=cpu/count,
                             actions=dict(collections.Counter(x[p]['method'] for x in rows)))
        h=policies['history']
        for p,k in policies.items():
            k.update(saved_by_history_bytes=k['bytes']-h['bytes'],saved_by_history_pct=(1-h['bytes']/k['bytes'])*100,
                     extra_history_ms_per_job=(h['total_cpu_ms']-k['total_cpu_ms'])/count)
        fixed=min(METHODS,key=lambda m:policies[m]['bytes'])
        winner=collections.Counter(min(METHODS,key=lambda m:int(x[m]['wire'])) for x in rows)
        win2=collections.Counter(min(('boundary','bloom8'),key=lambda m:int(x[m]['wire'])) for x in rows)
        return dict(jobs=count,common_cpu_ms=common,best_fixed=fixed,
                    per_query_fixed_wins=dict(winner),paired_boundary_bloom8_wins=dict(win2),policies=policies)
    result=dict(first_hour_rule=train, optimistic_rule=hindsight,
                first_hour=group([i for i in d if i<=258],True))
    if full:
        result['whole_migration']=group(list(d),True)
        result['after_first_hour']=group([i for i in d if i>=259],False)
    file=HERE/('results.json' if full else 'first-hour-results.json')
    file.write_text(json.dumps(result,indent=2)+'\n')
    print('policy',train,hindsight)
    for g in ('first_hour','whole_migration','after_first_hour'):
        if g not in result:continue
        e=result[g]
        print(g,e['jobs'],e['best_fixed'],e['paired_boundary_bloom8_wins'])
        for p in ['history',e['best_fixed'],'threshold','strong-threshold','first-hour-fit','same-trace-optimistic','incremental-exact']:
            r=e['policies'][p];print(p,r['bytes'],round(r['ms_per_job'],3),round(r['saved_by_history_pct'],3),round(r['extra_history_ms_per_job'],3))
if __name__=='__main__':
    run('first' not in sys.argv)
