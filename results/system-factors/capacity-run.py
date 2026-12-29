"""Run one repetition: PYTHONHASHSEED=0 PYTHONPATH=. .venv/bin/python ... python|jmt 0|1|2"""
import csv,gzip,hashlib,io,json,subprocess,sys
from pathlib import Path
from unittest.mock import patch

D=Path(__file__).resolve().parent
ROOT=D.parents[1]; BASE=ROOT/'results/cache-lifetime'; WORK=ROOT/'work/system-factors/capacity'
sys.path[:0]=[str(BASE),str(ROOT)]
import replay as bench

class TooLarge(Exception):
    pass

def cold_cost(arm):
    if arm in bench.ROUTER:
        x=(bench.compact_audit.setup('batch-cache') if arm=='cmp-router' else bench.common.setup('compact-deep',None))[0]
        return x.peak + bench.engine.ROUTE_STORAGE
    if arm==bench.miller.MILLER: return bench.miller.persistent(bench.miller.setup(arm)[0])
    return bench.common.setup(arm,None)[0].peak

def main(kind,rep):
    state=BASE/'data-manifest.json'; meta=json.loads(state.read_text())
    assert hashlib.sha256(bench.INPUT.read_bytes()).hexdigest()==meta['input_sha256']
    WORK.mkdir(exist_ok=True,parents=True)
    if kind=='python': initial,events=bench.fresh72_replay.load_trace(bench.INPUT)
    budgets=(256,384,4096); arms=bench.ARMS if kind=='python' else ('jmt',)
    for kib in budgets[rep:]+budgets[:rep]:
        budget=kib*1024; folder=WORK/str(kib);folder.mkdir(exist_ok=True)
        for ttl in ([0,1] if rep!=1 else [1,0]):
            for arm in arms[rep:]+arms[:rep]:
                output=folder/f'{arm}-{ttl}d-r{rep}.json'
                if output.exists():continue
                if kind=='python':
                    cold=cold_cost(arm)
                    orig=bench.miller.persistent
                    def measure(client):
                        mem=orig(client)
                        if mem>budget:raise TooLarge(mem)
                        return mem
                    with patch.object(bench,'OUT',folder),patch.object(bench.r,'LIMIT',budget),patch.object(bench.miller,'persistent',measure):
                        try:
                            if cold>budget:raise TooLarge(cold)
                            bench.run(initial,events,meta,arm,ttl,rep);continue
                        except TooLarge as exc:
                            row=dict(arm=arm,rep=rep,ttl=ttl,status='infeasible',required_B=exc.args[0],stage='cold' if cold>budget else 'during-replay')
                            (folder/f'{arm}-{ttl}d-queries.csv.tmp').unlink(missing_ok=True)
                else:
                    binary=ROOT/'work/cache-lifetime/jmt-build/target/release/proofcache-native-jmt'
                    qfile=folder/f'jmt-{ttl}d-r{rep}.tmp'
                    proc=subprocess.run([binary,bench.INPUT,'farcaster','caller','cache',str(budget),str(meta['block_start']),str(43200*ttl),qfile,'rows'],capture_output=True,text=True,check=True)
                    r,=csv.DictReader(io.StringIO(proc.stdout))
                    assert r['answer_digest']==meta['read_answers_sha256'] and int(r['peak_client_B'])<=budget
                    assert int(r['queries'])==meta['queries'] and int(r['write_groups'])==meta['write_groups']
                    n=b=t=all_n=all_b=0;h=hashlib.sha256()
                    with qfile.open() as f:
                        for z in csv.DictReader(f):
                            req,repB=int(z['request_B']),int(z['reply_B']);h.update(req.to_bytes(4,'big')+repB.to_bytes(4,'big'))
                            all_b+=req+repB;all_n+=1
                            if z['category']=='switch':n+=1;b+=req+repB;t+=int(z['query_cpu_ns'])
                    assert all_n==meta['queries'] and all_b==int(r['bytes']) and n==35654
                    row=dict(arm=arm,rep=rep,ttl=ttl,native=r,switch_B=b,switch_cpu_ns=t,wire_sha256=h.hexdigest())
                    qfile.unlink()
                output.write_text(json.dumps(row,indent=1)+'\n')
if __name__=='__main__':
    main(sys.argv[1],int(sys.argv[2]))
