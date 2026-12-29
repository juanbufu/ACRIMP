"""Account for common processing of the actual successful binding updates in original order."""
import csv,gzip,json,statistics,time
from replay import HERE,addr,bench,leaf,load_logs

seq=[json.loads(l) for l in gzip.decompress((HERE/'whole-inputs.jsonl.gz').read_bytes()).splitlines()]
logs=load_logs()
samples=[[] for _ in seq]
for _ in range(3):
    state={}
    leaves={}
    for i,r in enumerate(seq):
        stamp=time.process_time_ns()
        for fid,custody in r['bindings']:
            key=bytes.fromhex(custody[2:])
            li,emitted=logs[r['tx'],key]
            assert emitted==fid and key not in state
            row=dict(fid=fid,to=addr(key),chain_id=10,block_number=r['block'],log_index=li,transaction_hash=r['tx'])
            entry={bench.row_id(row):row}
            state[key]=entry
            leaves[key]=leaf(addr(key),entry)
        samples[i].append((time.process_time_ns()-stamp)/1e6)
with (HERE/'update-cpu.csv').open('w') as f:
    w=csv.writer(f); w.writerow(['index','update_ms']);w.writerows((i,statistics.median(times)) for i,times in enumerate(samples))
print('common update CPU ms',sum(map(statistics.median,samples)))
