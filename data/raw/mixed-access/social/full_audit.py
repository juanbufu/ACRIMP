import collections,gzip,json
from concurrent.futures import ThreadPoolExecutor
from audit import get_chunk
from replay import HERE
seq=[json.loads(l) for l in gzip.decompress((HERE/'whole-inputs.jsonl.gz').read_bytes()).splitlines()]
first=json.loads((HERE/'rpc-audit.json').read_text())
start,end=first['last_block']+1,seq[-1]['block']
with ThreadPoolExecutor(6) as pool:
    rows=[r for group in pool.map(get_chunk,[(a,min(a+35,end)) for a in range(start,end+1,36)]) for r in group]
assert len(rows)==len({(r[0],r[1]) for r in rows}) and rows==sorted(rows,key=lambda r:(r[0],r[1]))
groups=collections.defaultdict(list)
for b,li,tx,topics,dat in rows:
    assert topics[0]==first['register_sig']
    groups[tx].append([int(topics[2],16),'0x'+topics[1][-40:]])
rest=[r for r in seq if r['block']>=start]
assert set(groups)=={r['tx'] for r in rest}
for r in rest:assert groups[r['tx']]==r['bindings']
print('audited',len(rest),'further calls,', len(rows),'further events')
(HERE/'whole-rpc-audit.json').write_text(json.dumps(dict(calls=len(seq),register_logs=len(rows)+first['register_logs'],start=first['first_block'],end=end,other_registry_logs_in_window=0),indent=2))
