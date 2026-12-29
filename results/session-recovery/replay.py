"""Run from repository root: PYTHONPATH=. .venv/bin/python results/session-recovery/replay.py"""
import argparse
import csv
import gzip
import json
import struct
from contextlib import ExitStack
from hashlib import file_digest, sha256
from pathlib import Path
from time import process_time_ns as now
from types import FunctionType, SimpleNamespace
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import (adaptive_directory, adaptive_fused, compact_audit, fresh72_replay,
    hybrid_engine as engine, hybrid_farcaster4k as common, page4k_index as ix, paper_pickle_bench, rival)

HERE = Path(__file__).resolve().parent
INPUT = r.ROOT / 'work/cache-lifetime/inputs.tsv'
ORIG = r.ROOT / 'results/cache-lifetime/outputs'
ARMS = ('proofcache', 'cmp-router')
POLICIES = [('none', 0)] + [(k, p) for p in (1000,100) for k in ('client','server','drop')]
FIELDS = 'seq injected outcome first_req first_reply retry_req retry_reply'.split()
NACK, RESET, HINT = b'!', b'\xff', b'P'

class Lost(Exception):
    pass

class Link:
    """Only substitute the two outer Reader constructions in the original exchange."""
    def __getattr__(self, name):
        return getattr(r, name)

    def begin(self, row, root, lost=False, on_reset=None):
        self.row, self.root, self.lost, self.on_reset = row, root, lost, on_reset
        self.req = self.reply = self.server_start = self.server_ns = 0
        self.reset_seen = False

    def Reader(self, data):
        if not self.req:
            assert data[:r.POS.size] == self.row.version() and not data.startswith(RESET)
            raw = RESET + data if self.on_reset is not None else data
            self.req = len(raw)
            self.server_start = now()
            if raw.startswith(RESET):
                self.reset_seen = True
                self.on_reset()
                raw = raw[len(RESET):]
            assert self.reset_seen == (self.on_reset is not None)
            return r.Reader(raw)
        assert self.reply == 0, 'unexpected third Reader in codec'
        # Both complete routers use point mode throughout this month. Deliver the real
        # one-byte hint even when the receiver subsequently rejects the proof packet.
        assert data[:r.POS.size+32] == self.row.version()+self.root
        frame = data + HINT
        self.reply = len(frame)
        self.server_ns = now()-self.server_start
        if self.lost: raise Lost()
        assert frame[-1:] == HINT
        return r.Reader(frame[:-1])

def hooked(fn, link):
    f = FunctionType(fn.__code__, {**fn.__globals__, 'r':link}, fn.__name__, fn.__defaults__, fn.__closure__)
    return f

def cache_loss(s, arm, where):
    # Preserve the other endpoint and its knowledge; only the proof/session
    # caches disappear. Farcaster never admits snapshot under this budget.
    c, m = s.deep
    if where=='client':
        client = paper_pickle_bench.policies.make_client('points',65535)
        old_size = client.memo.cost()
        client.memo = adaptive_directory.Memo(m.mode if not m.compact else 'compact-'+m.mode)
        client.size += client.memo.cost()-old_size
        client.peak = client.size
        s.deep = client, m
    elif where=='server':
        sender = adaptive_directory.Memo('compact-deep' if arm=='proofcache' else 'compact-frontier')
        if arm=='cmp-router':
            sender.answer_mirror = rival.Mirror()
            sender.last_root = None
        s.deep = c, sender
        s.last_deep=s.cursor=None
        s.credit=0
    assert not s.want_full and s.table is None

def plan(events, meta):
    day = -1; seen=set(); warm=seq=0
    schedule = {p:set() for p in (100,1000)}
    for row, who, edits in events:
        if edits: continue
        seq += 1
        new=(row.b-meta['block_start'])//meta['blocks_per_day']
        if new!=day: day=new; seen.clear()
        if who in seen:
            warm+=1
            for period,ids in schedule.items():
                if not warm%period: ids.add(seq)
        seen.add(who)
    assert seq==meta['queries']
    return schedule

def run(initial, events, meta, arm, kind, period, schedule, rep):
    out = HERE/'outputs'; out.mkdir(exist_ok=True)
    tag=f'{arm}-{kind}-{period}'
    tally=dict.fromkeys(FIELDS[3:],0)
    counts=dict.fromkeys(('injected','timeout','server_reject','client_reject','recoveries','wrong_accept','full','queries','writes'),0)
    bld=setup=update=query=reset=server_codec=peak=0
    wire,roots,idxs,clean_hash = (sha256() for _ in range(4))
    link=Link()
    if arm=='proofcache':
        exchange = hooked(adaptive_fused.execute,link)
    else:
        compact=hooked(compact_audit.exchange,link)
        def exchange(row,client,sender,state,hist):
            rec,peak = compact('batch-cache',(client,sender),row,state)
            assert peak==client.peak
            rec['server_ns']=link.server_ns
            return rec
    hist = json.loads((ORIG/f'{arm}-1d-r0.json').read_text())
    with ExitStack() as stack:
        stack.enter_context(ix.codec())
        stack.enter_context(patch.object(engine, 'adaptive_fused', SimpleNamespace(execute=exchange)))
        if arm=='cmp-router':
            stack.enter_context(patch.object(engine, 'paper_pickle_bench',SimpleNamespace(clients=lambda *_:compact_audit.setup('batch-cache'))))
        ref = csv.DictReader(stack.enter_context(gzip.open(ORIG/f'{arm}-1d-queries.csv.gz','rt'))) if kind=='none' else None
        if rep==0:
            raw = csv.writer(stack.enter_context(gzip.open(out/f'{tag}.csv.gz','wt',compresslevel=6,newline='')))
            raw.writerow(FIELDS)
        t=now(); state=ix.Index(initial); bld=now()-t
        t=now(); sessions={}; book=engine.PriceBook(initial,False); view=common.EditView(state); setup=now()-t
        assert not book.fits(r.LIMIT)
        current_day=0; seq=0
        for row,who,edits in events:
            if edits:
                t=now(); book.observe(edits,view); state.update(edits); update+=now()-t
                counts['writes']+=1
                assert not book.fits(r.LIMIT)
                continue
            seq+=1; day=(row.b-meta['block_start'])//meta['blocks_per_day']
            if day!=current_day:
                t=now(); sessions.clear(); state.sender=None; reset+=now()-t
                current_day=day
            if who not in sessions:
                t=now(); sessions[who]=engine.Session('rent', r.LIMIT); setup+=now()-t
            inject=seq in schedule
            if inject:
                idxs.update(seq.to_bytes(4,'big')); counts['injected']+=1
                assert sessions[who].deep is not None
            rec=None; outcome='ok'; retry_b=(0,0)
            t=now()
            if inject and kind in ('client','server'): cache_loss(sessions[who],arm,kind)
            link.begin(row,state.root,inject and kind=='drop')
            try:
                rec=sessions[who].query(row,state,book,r.DOMAIN)
            except (ValueError,Lost) as exc:
                if str(exc) in ('wrong FID','wrong result','wrong authenticated value'):
                    counts['wrong_accept']+=1
                    raise AssertionError(('wrongly authenticated',arm,kind,period,seq)) from exc
                if isinstance(exc,Lost):
                    assert link.reply
                    outcome='timeout'
                elif link.reply:
                    outcome='client_reject'
                else:
                    assert link.req and str(exc)=='unavailable address reference', (seq,repr(exc))
                    link.reply=len(NACK)
                    assert NACK==b'!'
                    link.server_ns=now()-link.server_start
                    outcome='server_reject'
            first_b = (link.req,link.reply)
            server_codec+=link.server_ns
            if rec is None:
                assert kind!='none' and outcome!='ok'
                counts[outcome]+=1
                # Abandon the old pair: even a failed decode may have touched scratch
                # entries in the old cache. Bind retry to original row, keys and root.
                session=sessions[who]
                cache_loss(session,arm,'client')
                # The sender is still stale until the serialized RESET is parsed.
                # Session.query passed this sender object to the unchanged codec;
                # retain its identity and reset its actual contents at dispatch.
                def apply_reset():
                    old=session.deep[1]
                    cache_loss(session,arm,'server')
                    fresh=session.deep[1]
                    old.__dict__=fresh.__dict__
                    old.state=state
                    session.deep=(session.deep[0],old)
                link.begin(row,state.root,on_reset=apply_reset)
                rec=sessions[who].query(row,state,book,r.DOMAIN)
                assert link.reset_seen
                retry_b=(link.req,link.reply); server_codec+=link.server_ns
                assert retry_b==(rec['request_B']+1,rec['reply_B'])
                counts['recoveries']+=1
            else:
                assert first_b==(rec['request_B'],rec['reply_B'])
            query+=now()-t
            assert rec['rounds']==1 and rec['full_n']==0 and rec['peak_B']<=r.LIMIT
            peak=max(peak,rec['peak_B'])
            amounts=first_b+retry_b
            for name,v in zip(tally,amounts,strict=True): tally[name]+=v
            counts['queries']+=1
            if ref is not None:
                old=next(ref)
                assert (seq,who.hex(),row.b,*first_b)==(int(old['seq']),old['caller'],int(old['block']),int(old['request_B']),int(old['reply_B']))
            wire.update(struct.pack('>4I',*amounts))
            clean_hash.update(struct.pack('>2I',*first_b))
            roots.update(row.version()+state.root+b''.join(v.to_bytes(32,'big') for v in row.truth))
            if rep==0: raw.writerow((seq,int(inject),outcome,*amounts))
        assert ref is None or next(ref,None) is None
    assert seq==meta['queries'] and counts['writes']==meta['write_groups']
    assert roots.hexdigest()==hist['roots_answers_sha256'] and state.root.hex()==hist['root']
    assert counts['injected']==len(schedule) and (kind!='none' or clean_hash.hexdigest()==hist['wire_sha256'])
    assert counts['recoveries']==sum(counts[k] for k in ('server_reject','client_reject','timeout'))
    result=dict(arm=arm,kind=kind,period=period,rep=rep,**counts,**tally,total_B=sum(tally.values()),extra_rounds=counts['recoveries'],
                request_reset_B=counts['recoveries'],reply_nack_B=counts['server_reject'],peak_client_B=peak,build_ns=bld,setup_ns=setup,
                update_ns=update,query_ns=query,daily_reset_ns=reset,server_codec_ns=server_codec,total_ns=bld+setup+update+query+reset,
                wire_sha256=wire.hexdigest(),clean_first_wire_sha256=clean_hash.hexdigest(),fault_positions_sha256=idxs.hexdigest(),
                roots_answers_sha256=roots.hexdigest(),final_root=state.root.hex())
    path=out/f'{tag}-r{rep}.json'
    path.write_text(json.dumps(result,indent=1)+'\n')
    print(arm,kind,period,rep,result['total_B'],counts['recoveries'],round(result['total_ns']/1e9,3),flush=True)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--rep',type=int,nargs='+',default=[0,1,2])
    ap.add_argument('--kind',nargs='+',choices=('none','client','server','drop'),default=['none','client','server','drop'])
    a=ap.parse_args(); meta=json.loads(INPUT.with_suffix('.json').read_text())
    with INPUT.open('rb') as f: assert file_digest(f,'sha256').hexdigest()==meta['input_sha256']
    initial,events=fresh72_replay.load_trace(INPUT); plans=plan(events,meta)
    for rep in a.rep:
        for j,(kind,period) in enumerate(POLICIES[::1 if rep%2==0 else -1]):
            if kind not in a.kind: continue
            for arm in ARMS[::1 if (j+rep)%2==0 else -1]:
                run(initial,events,meta,arm,kind,period,plans.get(period,set()),rep)

if __name__=='__main__': main()
