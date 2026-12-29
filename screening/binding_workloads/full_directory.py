"""Full, authenticated directory sensitivity. Run as a module, in a separate process."""
import argparse
import csv
import hmac
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

from screening.daily_binding import auth, replay

OUT = replay.ROOT / 'results' / 'binding-workloads'
BUDGET = 8 << 20

def page_root(prefix, raw):
    records = auth.decode_page(raw)
    if any(key[0] != prefix for key in records):
        raise ValueError("unexpected shard")
    leaf_hashes = [auth._leaf(k, v) for k, v in records.items()]
    return auth._commit(prefix, len(records), auth._levels(leaf_hashes)[-1][0])

class Mirror:
    def __init__(self):
        self.pages = [None] * 256
        self.roots = [None] * 256
        self.previous = b''

    def size(self):
        return (8192 + sys.getsizeof(self.pages) + sys.getsizeof(self.roots)
                + sum(sys.getsizeof(v) for v in self.pages if v is not None)
                + sum(sys.getsizeof(v) for v in self.roots if v is not None))

    def accept(self, token, reply):
        reader = replay.Reader(reply)
        header = reader.take(replay.POS.size + 32)
        sig = reader.take(32)
        if (header[:replay.POS.size] != token or
                not hmac.compare_digest(sig, hmac.digest(replay.KEY, replay.DOMAIN + header, 'sha256'))):
            raise ValueError("invalid checkpoint")
        replacements = {}
        if not self.previous:
            if reader.take(1) != b'F':
                raise ValueError("missing bootstrap")
            for s in range(256):
                replacements[s] = reader.frame()
        else:
            if reader.take(1) != b'D':
                raise ValueError("missing update")
            patch = auth._unpack(reader.frame(), deletions=True)
            by_shard = {}
            for k,v in patch.items():
                by_shard.setdefault(k[0], []).append((k, v))
            for s, edits in by_shard.items():
                page = auth.decode_page(self.pages[s])
                for k,v in edits:
                    if v:
                        page[k] = v
                    else:
                        page.pop(k, None)
                replacements[s] = auth.encode_page(page)
        reader.done()
        roots = self.roots.copy()
        for s, raw in replacements.items():
            roots[s] = page_root(s, raw)
        if auth._levels(roots)[-1][0] != header[replay.POS.size:]:
            raise ValueError("directory root mismatch")
        for s, raw in replacements.items():
            self.pages[s] = raw
        self.roots = roots
        self.previous = token

def reply(state, request, previous, delta):
    reader = replay.Reader(request)
    flag, token = reader.take(1), reader.take(replay.POS.size)
    if flag == b'F' and not previous:
        payload = b'F' + b''.join(replay.framed(state.page(s)) for s in range(256))
    elif flag == b'D' and previous and reader.take(replay.POS.size) == previous:
        payload = b'D' + replay.framed(auth._pack(sorted(delta.items())))
    else:
        raise ValueError("unknown session version")
    reader.done()
    header = token + state.root
    return header + hmac.digest(replay.KEY, replay.DOMAIN + header, 'sha256') + payload

def run_full(initial, rows):
    ns = replay.NOW
    stats = Counter()
    t=ns()
    state=auth.State(initial)
    stats['index_init_ns']=ns()-t
    t=ns()
    mirror=Mirror()
    stats['client_ns']=ns()-t
    delta={}
    previous=b''
    for row in rows:
        if row.q:
            t=ns()
            token=row.version()
            cold=not mirror.previous
            request=(b'F'+token if cold else b'D'+token+mirror.previous)
            t1=ns()
            wire=reply(state,request,previous,delta)
            previous=token
            delta.clear()
            t2=ns()
            mirror.accept(token,wire)
            answers={}
            for prefix,keys in replay.group(row.q).items():
                answers.update(auth.lookup_page(mirror.pages[prefix],keys))
            t3=ns()
            check=tuple(answers[k] for k in row.q)
            if check!=row.truth:
                raise ValueError("mirror FID mismatch")
            stats['client_ns']+=t1-t+t3-t2
            stats['server_ns']+=t2-t1
            stats['requests']+=1
            stats['keys']+=len(row.q)
            size=mirror.size()
            assert size<=BUDGET
            stats['peak_cache_B']=max(size,stats['peak_cache_B'])
            stats['request_B']+=len(request)
            stats['reply_B']+=len(wire)
            if cold:
                stats['bootstrap_B']=len(wire)+len(request)
                stats['bootstrap_server_ns']=t2-t1
                stats['bootstrap_client_ns']=t3-t2+t1-t
        t=ns()
        state.update(row.writes)
        stats['common_update_ns']+=ns()-t
        t=ns()
        for k,v in row.writes:
            delta[k]=v
        stats['server_ns']+=ns()-t
    stats['bytes']=stats['request_B']+stats['reply_B']
    stats['total_cpu_ns']=sum(stats[k] for k in ['index_init_ns','common_update_ns','client_ns','server_ns'])
    return stats

def main():
    from screening.binding_workloads import schedules, policies, bench
    p=argparse.ArgumentParser()
    p.add_argument('--reps',type=int,default=3)
    args=p.parse_args()
    replay.LIMIT=BUDGET  # isolated process; shared validators and each competing client use the same cap
    original,rows=replay.inputs()
    head=bench.split_state(original,rows)
    choices=json.loads((OUT/'selection.json').read_text())
    options={k:(k,v) for k,v in choices.items() if k in policies.TUNINGS}
    assert {'rent','q_threshold','freq_threshold','points','incremental','refetch'}<=set(options)
    options.update(rent_active50=('rent',50), q_threshold8=('q_threshold',8))
    records=[]
    for seed in (41,73,101):
        schedule=schedules.make_schedule(original,rows,'mixed16',seed,1)
        test=[r for r in schedule if r.b>=replay.SPLIT]
        for rep in range(args.reps):
            def ordinary():
                stats,_,_=bench.one(head,test,options,rep)
                for s in stats:
                    records.append(dict(seed=seed,repeat=rep,total_cpu_ns=s['total_ns'],common_update_ns=s['update_ns'],**s))
            def complete():
                records.append(dict(seed=seed,repeat=rep,strategy='full_mirror',**run_full(head,test)))
            for measure in ([ordinary,complete] if rep%2==0 else [complete,ordinary]):
                measure()
        print('completed',seed,flush=True)
    replay.write_csv(OUT/'full-repeats.csv',records)
    groups={}
    for r in records:
        groups.setdefault((r['seed'],r['strategy']),[]).append(r)
    summary=[]
    for (seed,method),rr in groups.items():
        row=dict(seed=seed,strategy=method,reps=len(rr))
        for k in ['bytes','peak_cache_B','request_B','reply_B','bootstrap_B']:
            vals={x.get(k,0) for x in rr}
            assert len(vals)==1,(method, k,vals)
            row[k]=vals.pop()
        for k in ['client_ns','server_ns','common_update_ns','index_init_ns','total_cpu_ns','bootstrap_client_ns','bootstrap_server_ns']:
            row[k[:-3]+'_ms']=round(statistics.median(x.get(k,0) for x in rr)/1e6,3)
        summary.append(row)
    replay.write_csv(OUT/'full-summary.csv',summary)
    print('saved',len(summary),'summaries')
if __name__=='__main__':main()
