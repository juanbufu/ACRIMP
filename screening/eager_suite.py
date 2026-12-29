"""V2 train/freeze/fresh-holdout experiment for eager authenticated repair.

V1 samples are development data. Two independent 32,768-record slices of the
previously unused 65,536-record reserve are the fresh holdout. No live network.
"""
import csv
import hashlib
import json
from pathlib import Path
import random
import statistics
import time

from screening.adaptive_suite import load_data, corrupt, latency, summarize, save_csv, source_hash, NETWORKS
from screening.repair import run_case as fixed_case

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results/eager-adaptive-repair'
BASELINES = (['full'] + [kind+':'+str(width) for kind in ('fixed','lazyfixed')
                         for width in (1,4,16,64,256,1024,4096)] +
             ['jump'+str(fanout)+':'+str(width) for fanout in (2,4,16,64,128,256)
              for width in (1,4,16,64)])
INITIAL_WIDTHS = (16,64,256,1024)
TRAIN_MODES = ('clean','sparse1','sparse8','burst8','rate001','dense25')
TEST_MODES = TRAIN_MODES + ('burst256',)


def damage(records, mode, seed):
    if mode != 'burst256':
        return corrupt(records,mode,seed)
    start = random.Random(f'{seed}:{len(records)}:burst256').randrange(len(records)-256+1)
    changed=list(records)
    for i in range(start,start+256):
        r=changed[i]; middle=len(r)//2
        changed[i]=r[:middle]+bytes([r[middle]^1])+r[middle+1:]
    return changed,256


def invoke(records, corrupted, method, network, width=None):
    if method == 'eager':
        from screening.eager_adaptive_repair import run_case
        _, bandwidth, rtt=network
        return run_case(records,corrupted,initial_width=width,codec='zstd',rtt_ms=rtt,
                        bandwidth_bytes_s=bandwidth,prior_fault_rate=.001,max_refinements=1)
    return fixed_case(records,corrupted,method,codec='zstd')


def tuned(train, network):
    name,bw,rtt=network
    scores={m:statistics.mean(latency(r,bw,rtt) for r in train if r['policy']==m)
            for m in BASELINES}
    eager={str(w):statistics.mean(latency(r,bw,rtt) for r in train
                                  if r['policy']=='eager' and r['network']==name and r['initial_width']==w)
           for w in INITIAL_WIDTHS}
    return {'baseline':min(scores,key=lambda m:(scores[m],BASELINES.index(m))),
            'initial_width':int(min(eager,key=lambda w:(eager[w],int(w)))),
            'baseline_scores_ms':scores,'eager_scores_ms':eager,
            'family_winners':{f:min((m for m in BASELINES if (m=='full' if f=='full' else m.startswith(f))),
                                   key=lambda m:scores[m]) for f in ('full','fixed','lazyfixed','jump')}}


def main():
    OUT.mkdir(exist_ok=True,parents=True)
    splits,split_info=load_data()
    engine=ROOT/'screening/eager_adaptive_repair.py'
    if not engine.exists():
        raise RuntimeError('wait for frozen eager engine before starting')
    reserve=splits['large65536']
    holdout={'fresh32768-a':reserve[:32768],'fresh32768-b':reserve[32768:]}
    train=[]
    for seed in (17,29):
        for mode in TRAIN_MODES:
            damaged,count=damage(splits['train4096'],mode,seed)
            order=list(BASELINES)
            random.Random(f'{seed}:{mode}:baseline').shuffle(order)
            for method in order:
                r=summarize(invoke(splits['train4096'],damaged,method,None))
                r.update(policy=method,network='all',split='train4096',seed=seed,mode=mode,injected_faults=count)
                train.append(r)
            for network in NETWORKS:
                for width in INITIAL_WIDTHS:
                    r=summarize(invoke(splits['train4096'],damaged,'eager',network,width))
                    r.update(policy='eager',network=network[0],initial_width=width,split='train4096',seed=seed,mode=mode,injected_faults=count)
                    train.append(r)
    save_csv(OUT/'train.csv',train)
    choices={net[0]:tuned(train,net) for net in NETWORKS}
    config={'created_unix':time.time(),'selected':choices,'train_seeds':[17,29],'test_seeds':[97,113],
            'networks':NETWORKS,'train_modes':TRAIN_MODES,'test_modes':TEST_MODES,'baseline_grid':BASELINES,
            'candidate_initial_width_grid':INITIAL_WIDTHS,'max_refinements':1,'prior_ignored_by_v2':.001,
            'training_objective':'Mean CPU+actual bytes/BW+RTT*rounds, equal-weight six synthetic fault modes and two seeds; same criterion for baseline and candidate',
            'data':split_info,'holdout':{'fresh32768-a':'first 32768 of reserved disjoint large65536',
                                        'fresh32768-b':'remaining32768 of reserved disjoint large65536'},
            'engine_sha256':source_hash(engine),'suite_sha256':source_hash(Path(__file__)),
            'baseline_sha256':source_hash(ROOT/'screening/repair.py'),
            'boundaries':'Known V1 data is development. 65536-record reserve not used by V1. Trusted root and available honest recovery replica. Same-length synthetic corruption, not observed Hop incidents. Network is modeled, not measured.'}
    (OUT/'frozen-config.json').write_text(json.dumps(config,indent=2)+'\n')
    print('FROZEN '+json.dumps({n:{'baseline':c['baseline'],'width':c['initial_width']} for n,c in choices.items()}),flush=True)
    results,diagnostics,repeats=[],[],[]
    for split,records in holdout.items():
        for seed in (97,113):
            for mode in TEST_MODES:
                damaged,count=damage(records,mode,seed)
                baseline_rows=[]
                order=list(BASELINES)
                random.Random(f'{split}:{seed}:{mode}').shuffle(order)
                for method in order:
                    r=summarize(invoke(records,damaged,method,None))
                    r.update(policy=method,split=split,seed=seed,mode=mode,injected_faults=count)
                    baseline_rows.append(r);diagnostics.append(r)
                for network in NETWORKS:
                    name,bw,rtt=network
                    selected=choices[name]['baseline'];width=choices[name]['initial_width']
                    fixed_samples=[r for r in baseline_rows if r['policy']==selected]
                    eager_samples=[]
                    for repeat in range(3):
                        order=['eager',selected] if repeat%2==0 else [selected,'eager']
                        for method in order:
                            if method==selected and repeat==0:
                                continue
                            r=summarize(invoke(records,damaged,method,network,width))
                            r.update(policy=method,split=split,seed=seed,mode=mode,network=name,
                                     initial_width=width if method=='eager' else '',repeat=repeat,injected_faults=count)
                            repeats.append(r)
                            (eager_samples if method=='eager' else fixed_samples).append(r)
                    oracle=min(baseline_rows,key=lambda r:latency(r,bw,rtt))
                    for label,samples in [('train_selected',fixed_samples),('eager',eager_samples)]:
                        r=dict(samples[0])
                        for metric in ('cpu_ms','policy_ms','encoding_ms','construction_ms'):
                            if all(metric in x for x in samples):
                                r[metric]=statistics.median(float(x[metric]) for x in samples)
                        for metric in ('total_bytes','rounds'):
                            if len({x[metric] for x in samples})!=1:
                                raise AssertionError('nondeterministic protocol accounting')
                        r.update(label=label,network=name,split=split,seed=seed,mode=mode,injected_faults=count,
                                 baseline_method=selected,candidate_initial_width=width,timing_repeats=3,
                                 modeled_ms=latency(r,bw,rtt),oracle_method_diagnostic=oracle['policy'],
                                 oracle_modeled_ms_diagnostic=latency(oracle,bw,rtt))
                        r['modeled_cold_ms']=r['modeled_ms']+float(r['construction_ms'])
                        r.pop('repeat',None);results.append(r)
                print(f'DONE {split} {seed} {mode}',flush=True)
            save_csv(OUT/'heldout.csv',results)
            save_csv(OUT/'heldout-oracle-diagnostics.csv',diagnostics)
            save_csv(OUT/'heldout-timing-repeats.csv',repeats)
    print(json.dumps({'results':len(results),'diagnostics':len(diagnostics),'output':str(OUT)}),flush=True)


if __name__=='__main__':
    main()
