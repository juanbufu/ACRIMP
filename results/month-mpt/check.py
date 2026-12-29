"""Outside all timed runs: check saved files and rebuild the final map from scratch."""
import csv
import gzip
import hashlib
import json
from pathlib import Path
import sys

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]
sys.path.insert(0,str(ROOT))
from screening.binding_workloads import rival_mpt as m
source=ROOT/'work/cache-lifetime/inputs.tsv'
meta=json.loads((ROOT/'results/cache-lifetime/data-manifest.json').read_text())
state={}
writes=edits=reads=req=reply=0
wire=hashlib.sha256()
with source.open() as f, gzip.open(OUT/'mpt-queries.csv.gz','rt') as ledger:
    rows=iter(csv.DictReader(ledger))
    for line in f:
        a=line.rstrip().split('\t')
        if a[0]=='I':state[bytes.fromhex(a[1])]=int(a[2])
        elif a[0]=='W':
            writes+=1
            for pair in a[1].split(','):
                k,v=pair.split('=');k=bytes.fromhex(k);v=int(v);edits+=1
                if v:state[k]=v
                else:state.pop(k,None)
        else:
            reads+=1;r=next(rows);assert int(r['index'])==reads and r['position']==a[1]
            for pair in a[-1].split(','):
                k,v=pair.split('=');assert state.get(bytes.fromhex(k),0)==int(v)
            x,y=int(r['request_B']),int(r['reply_B'])
            req+=x;reply+=y;wire.update(x.to_bytes(4,'big')+y.to_bytes(4,'big'))
    assert next(rows,None) is None
assert len(state)==meta['final_members'] and (writes,edits,reads)==(meta['write_groups'],meta['key_writes'],meta['queries'])
root=m.bulk(state).root_hash.hex()
for i in range(3):
    d=json.loads((OUT/f'mpt-r{i}.json').read_text())
    assert (d['final_root'],d['key_writes_including_transient'],d['request_B'],d['reply_B'],d['wire_sha256'])==(root,edits,req,reply,wire.hexdigest())
print(f'{reads} queries, {writes} write groups, {edits} key writes; {len(state)} final members and final MPT root independently rebuilt.')
