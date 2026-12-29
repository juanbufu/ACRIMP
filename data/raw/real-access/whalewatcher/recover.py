"""Recover signed-by-commit publication history of real ETH balance polling batches."""
import collections
import hashlib
import json
import pathlib
import subprocess
import sys

root=pathlib.Path(__file__).parent
repo=sys.argv[1]
head='77320b5861798fe9d39d019f2edc82e1e76d3064'

def git(*args):
    return subprocess.check_output(['git','-C',repo,*args]).decode()

commits=git('log','--first-parent','--reverse','--format=%H|%s',head,'--','data/latest.json').splitlines()
records=[]
skipped=collections.Counter()
rosters={}
times=set()
for entry in commits:
    sha,subject=entry.split('|',1)
    snap=json.loads(git('show',sha+':data/latest.json'))
    if not subject.startswith('chore(data): refresh whale snapshot') or snap.get('_seed'):
        skipped['non_automated_or_seed']+=1
        continue
    eth=next(a for a in snap['assets'] if a['symbol']=='ETH')
    if eth.get('status')!='ok':
        skipped[eth.get('status','no_status')]+=1
        continue
    if not str(eth.get('source')).startswith('public JSON-RPC ('):
        skipped['non_rpc']+=1
        continue
    config=json.loads(git('show',sha+':config/assets.json'))
    tracked=next(a for a in config['assets'] if a['symbol']=='ETH')
    assert tracked['topSource']=='evm-curated-balances'
    keys=[a.lower() for a in tracked['curated']]
    assert len(keys)==len(set(keys)) and all(len(k)==42 for k in keys)
    assert all(h['address'].lower() in keys for h in eth['holders'])
    stamp=snap['generatedAt']
    assert stamp not in times
    times.add(stamp)
    digest=hashlib.sha256(b''.join(bytes.fromhex(k[2:]) for k in sorted(keys))).hexdigest()
    rosters.setdefault(digest,keys)
    records.append({'occurred_at':stamp,'commit':sha,'roster':digest,'q':len(keys),'returned_nonzero':len(eth['holders']),'rpc_source':eth['source']})
(root/'executions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
(root/'rosters.json').write_text(json.dumps(rosters,indent=2)+'\n')
count=collections.Counter(r['q'] for r in records)
meta=dict(repository='https://github.com/steliosk98/CryptoWhaleWatcher',head=head,examined=len(commits),success=len(records),excluded=skipped,counts=count,earliest=records[0],latest=records[-1],observed_changes=[r for r,p in zip(records[1:],records) if r['roster']!=p['roster']])
(root/'summary.json').write_text(json.dumps(meta,indent=2)+'\n')
print(json.dumps(meta))
