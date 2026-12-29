"""Verify on-disk slice hashes, payloads and row counts; report per-manifest coverage."""
from pathlib import Path
import gzip,hashlib,json
from concurrent.futures import ThreadPoolExecutor
P=Path(__file__).resolve().parent


def verify(name):
    f=P/(name+'.jsonl.gz');m=json.loads((P/(name+'.json')).read_text())
    assert hashlib.sha256(f.read_bytes()).hexdigest()==m['compressed_sha256']
    with gzip.open(f,'rb') as g:
        for part in m['parts']:
            h=hashlib.sha256()
            for i in range(part['canonical']):h.update(next(g))
            assert part['normalized_sha256']==h.hexdigest()
        assert not g.read(1)
    assert m['canonical']==sum(p['canonical'] for p in m['parts'])
    return name,m['canonical']


def main():
    manifests={}
    for stem in ['benchmark','executions','history','old-reported-window-sensitivity','narrow-bounds']:
        rows=list(map(json.loads,(P.parent/'aml-roaster'/(stem+'.jsonl')).read_text().splitlines()))
        if stem=='history':
            rg={(q['from_block'],q['to_block']) for r in rows if r['status'] in ('advanced_cursor','reported_attempts') for q in r.get('queries',[]) if q['to_block']-q['from_block']==199}
        elif rows[0].get('fetch_from'):
            rg={(r['fetch_from'],r['fetch_to']) for r in rows}
        else:
            rg={(r['from_block'],r['to_block']) for r in rows}
        manifests[stem]=[f'{lo}-{hi}' for lo,hi in sorted(rg)]
    needed=sorted({n for v in manifests.values() for n in v})
    with ThreadPoolExecutor(4) as pool:ns=dict(pool.map(verify,needed))
    result={k:dict(windows=len(v),rows_with_window_multiplicity=sum(ns[n] for n in v),files=v) for k,v in manifests.items()}
    (P/'source-summary.json').write_text(json.dumps(result,indent=2)+'\n')
    print({k:(x['windows'],x['rows_with_window_multiplicity']) for k,x in result.items()})

if __name__=='__main__':main()
