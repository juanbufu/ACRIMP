"""Sequential isolated benchmark runs: never compare concurrent CPU contention."""
import argparse, datetime, hashlib, json, os, platform, random, subprocess, sys, time
from pathlib import Path


def main():
    p=argparse.ArgumentParser();p.add_argument('--name',default='round1');p.add_argument('--pilot',action='store_true');p.add_argument('--resume',action='store_true');a=p.parse_args()
    root=Path(__file__).resolve().parents[1]
    out=root/'results'/'raw'/a.name;out.mkdir(parents=True,exist_ok=True)
    jobs=[]
    traces=sorted((root/'data'/'traces').glob('*.json'))
    if a.pilot:traces=[root/'data'/'traces'/'bundles-17.json']
    for trace in traces:
        for method in ['compact','working_set','full_leaves','full_tree','canopy','lru','greedy','two_swap','joint']:
            for capacity in ([0] if method in ['compact','working_set'] or method.startswith('full_') else ([64] if a.pilot else [64,512])):
                jobs.append({'trace':str(trace.relative_to(root)), 'method':method,'capacity':capacity,'compression':'none','pool_size':10})
    if not a.pilot:
        # Larger resident budgets and codec controls are predeclared, not selected
        # after seeing favorable results.
        for name in ['bundles','updates']:
            for method in ['greedy','two_swap','joint']:
                jobs.append({'trace':f'data/traces/{name}-17.json','method':method,'capacity':4096,'compression':'none','pool_size':10})
        for codec in ['gzip','zstd']:
            for method in ['compact','lru','greedy','two_swap','joint','full_leaves']:
                jobs.append({'trace':'data/traces/bundles-17.json','method':method,'capacity':64 if method not in ['compact','working_set','full_leaves'] else 0,'compression':codec,'pool_size':10})
        for pool in [8,12]:
            for method in ['greedy','two_swap','joint']:
                jobs.append({'trace':'data/traces/bundles-17.json','method':method,'capacity':64,'compression':'none','pool_size':pool})
    if not a.pilot:
        for name in ['bundles', 'uniform']:
            for method in ['compact','working_set','canopy','lru','greedy','two_swap','joint','full_leaves','full_tree']:
                jobs.append({'trace':f'data/long-traces/{name}-long-17.json','method':method,'capacity':64 if method not in ['compact','working_set','full_leaves','full_tree'] else 0,'compression':'none','pool_size':10})
        # All currently available positions participate in this greedy control.
        # One-swap search is unrestricted here; expensive planning stays charged.
        jobs.append({'trace':'data/traces/bundles-17.json','method':'greedy','capacity':64,'compression':'none','pool_size':4096})
    random.Random(20261105).shuffle(jobs)
    sources={str(f.relative_to(root)):hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(Path(__file__).resolve().parent.glob('*.py'))}
    code_hash=hashlib.sha256(json.dumps(sources,sort_keys=True).encode()).hexdigest()
    manifest={'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'python':sys.version,'platform':platform.platform(),'sources':sources,'code_hash':code_hash,'jobs':jobs,'sequential':True,'warm_state':'new worker process, new tree and empty cache for every job','status':'running'}
    mp=out/'manifest.json'
    if a.resume and mp.exists():
        old=json.loads(mp.read_text())
        if old['code_hash']!=code_hash:raise SystemExit('Source changed; choose a fresh --name to avoid mixed implementations')
    mp.write_text(json.dumps(manifest,indent=2)+'\n')
    failures=[]
    for i,j in enumerate(jobs):
        stem=f"{Path(j['trace']).stem}-{j['method']}-c{j['capacity']}-{j['compression']}-p{j['pool_size']}"
        dest=out/f'{stem}.json';log=out/f'{stem}.log'
        if a.resume and dest.exists():continue
        cmd=[sys.executable,'-m','acrimp.runner','--data','data/raw/hop-finalDistribution.csv','--trace',j['trace'],'--method',j['method'],'--capacity',str(j['capacity']),'--compression',j['compression'],'--pool-size',str(j['pool_size']),'--output',str(dest)]
        started=time.monotonic()
        print(f'{i+1}/{len(jobs)} START {stem}',flush=True)
        with log.open('w') as f:
            result=subprocess.run(cmd,cwd=root,stdout=f,stderr=subprocess.STDOUT,env={**os.environ,'PYTHONHASHSEED':'0'})
        duration=time.monotonic()-started
        event={'job':stem,'returncode':result.returncode,'seconds':duration}
        with (out/'progress.jsonl').open('a') as f:f.write(json.dumps(event)+'\n')
        print(f'{i+1}/{len(jobs)} END {stem} code={result.returncode} seconds={duration:.2f}',flush=True)
        if result.returncode:failures.append(stem)
    manifest.update(status='failed' if failures else 'complete',failures=failures,finished_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
    mp.write_text(json.dumps(manifest,indent=2)+'\n')
    if failures:raise SystemExit(f'{len(failures)} failed jobs')

if __name__=='__main__':main()
