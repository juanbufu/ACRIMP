"""Replay one clean arm per fresh process. Inject timers, not new codec logic."""
import argparse, hashlib, inspect, json, pathlib, platform, resource, time
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch
from screening.daily_binding import replay as r
from screening.binding_workloads import hybrid_engine as e, fresh72_replay as inp, page4k_index as ix
from screening.binding_workloads import compact_audit as ca, hybrid_farcaster4k as cf
from screening.binding_workloads import paper_pickle_bench as pb

OUT=pathlib.Path(__file__).resolve().parent
SRC=r.ROOT/'work/cache-lifetime/inputs.tsv'
now=time.process_time_ns

def instrument(fn, edits):
    src=inspect.getsource(fn)
    for old,new in edits:
        assert src.count(old)==1,old
        src=src.replace(old,new)
    env=dict(fn.__globals__, clock=now)
    exec(compile(src,inspect.getsourcefile(fn), 'exec'),env)
    return env[fn.__name__]

def run(arm, rep):
    ticks={'server_query_ns':0,'server_setup_ns':0,'client_query_ns':0,'mixed_reset_ns':0}
    compact=arm=='cmp-router'
    # Every operative statement below is from the original encoder.
    compact_fn=instrument(ca.exchange,[
        ('    cached = arm ==','    start=clock()\n    cached = arm =='),
        ('    rd = r.Reader(request)','    serving=clock()\n    rd = r.Reader(request)'),
        ('    rd = r.Reader(packet)','    verifying=clock()\n    rd = r.Reader(packet)'),
        ('return {"request_B":len(request),"reply_B":len(packet)}','return {"server_ns":verifying-serving,"client_ns":serving-start+clock()-verifying,"request_B":len(request),"reply_B":len(packet)}')])
    # Shared allocator builds a client and a sender together: time only the sender creation.
    pb_fn=instrument(pb.clients,[('    sender = factory()','    tserver=clock()\n    sender = factory()\n    counter["server_setup_ns"]+=clock()-tserver')])
    pb_fn.__globals__['counter']=ticks
    # ca.setup additionally initializes the compact sender's address mirror.
    setup_fn=instrument(ca.setup,[('        sender.answer_mirror =','        tserver=clock()\n        sender.answer_mirror ='),('        sender.last_root = None','        sender.last_root = None\n        counter["server_setup_ns"]+=clock()-tserver')])
    setup_fn.__globals__['counter']=ticks
    def compact_local(row,client,sender,state,history):
        return compact_fn('batch-cache',(client,sender),row,state)[0]
    # Reuse the original router; separate client setup and memo.begin from its setup bookkeeping.
    # Anchor timings at entering branch, after assigning mirror, and around receiver-only preflight.
    import textwrap
    orig=e.Session.query
    tx=textwrap.dedent(inspect.getsource(orig))
    def sub(old,new):
        nonlocal tx
        assert tx.count(old)==1,old
        tx=tx.replace(old,new)
    sub('        if self.deep is None:', '        before_deep=r.NOW()\n        if self.deep is None:')
    sub('        client, sender = self.deep','        after_create=r.NOW()\n        client, sender = self.deep')
    sub('        state.sender, sender.state = sender, state','        before_bind=r.NOW()\n        state.sender, sender.state = sender, state\n        after_bind=r.NOW()')
    sub('dispatched - started + r.NOW() - finished','before_deep - started + after_bind - before_bind + r.NOW() - finished')
    sub('    return rec','    rec["client_ns"] += before_bind-after_create + dispatched-after_bind\n    return rec')
    meta=json.loads(SRC.with_suffix('.json').read_text())
    with SRC.open('rb') as f: assert hashlib.file_digest(f,'sha256').hexdigest()==meta['input_sha256']
    mapping,events=inp.load_trace(SRC)
    ref=json.loads((OUT.parent/'cache-lifetime/outputs'/f'{arm}-1d-r0.json').read_text())
    with ExitStack() as stack:
        stack.enter_context(ix.codec())
        stack.enter_context(patch.object(pb,'clients',pb_fn))
        if compact:
            stack.enter_context(patch.object(e,'paper_pickle_bench',SimpleNamespace(clients=lambda *_:setup_fn('batch-cache'))))
            stack.enter_context(patch.object(e,'adaptive_fused',SimpleNamespace(execute=compact_local)))
        gl=dict(e.__dict__); exec(compile(tx,inspect.getsourcefile(orig),'exec'),gl)
        query=gl['query']
        t=now(); state=ix.Index(mapping); book=e.PriceBook(mapping,False); view=cf.EditView(state); ticks['build_ns']=now()-t
        wire,roots=hashlib.sha256(),hashlib.sha256()
        sessions={}; upd=queries=writes=epoch=resets=req=reply=cold=0
        meter=None
        if rep=='mem':
            from census import Census
            meter=Census(state,book,view,sessions)
        for row,caller,edits in events:
            if edits:
                if meter: meter.before_update(edits)
                t=now(); book.observe(edits,view); state.update(edits); upd+=now()-t
                writes+=1
                if meter: meter.after_update(edits,queries)
                continue
            day=(row.b-meta['block_start'])//43200
            if day!=epoch:
                if meter: meter.end_day(epoch)
                t=now(); sessions.clear(); state.sender=None; ticks['mixed_reset_ns']+=now()-t
                epoch=day; resets+=1
            if caller not in sessions:
                t=now(); sessions[caller]=e.Session('rent',r.LIMIT); ticks['server_setup_ns']+=now()-t
                cold+=1
            rec=query(sessions[caller],row,state,book,r.DOMAIN)
            assert not rec['full_n'] and rec['peak_B']<=r.LIMIT
            ticks['server_query_ns']+=rec['server_ns']; ticks['client_query_ns']+=rec['client_ns']
            q,p=rec['request_B'],rec['reply_B']; req+=q; reply+=p; queries+=1
            wire.update(q.to_bytes(4,'big')+p.to_bytes(4,'big'))
            roots.update(row.version()+state.root+b''.join(v.to_bytes(32,'big') for v in row.truth))
            if meter: meter.read(caller,queries,day)
        if meter: meter.finish(arm,epoch)
    assert (queries,writes,resets,cold)==(meta['queries'],meta['write_groups'],ref['purges'],ref['stats']['all']['cold'])
    assert (wire.hexdigest(),roots.hexdigest(),req,reply)==(ref['wire_sha256'],ref['roots_answers_sha256'],ref['stats']['all']['request_B'],ref['stats']['all']['reply_B'])
    if meter: return
    ticks['update_ns']=upd
    result=dict(arm=arm,rep=rep,**ticks,
        server_ns=ticks['build_ns']+upd+ticks['server_setup_ns']+ticks['server_query_ns'],
        mac_combined_process_peak_RSS_B=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        platform=platform.platform(),python=platform.python_version(),queries=queries,updates=writes,caller_days=cold,
        wire_sha256=wire.hexdigest(),roots_answers_sha256=roots.hexdigest(),request_B=req,reply_B=reply)
    (OUT/f'{arm}-{rep}.json').write_text(json.dumps(result,indent=2)+'\n')
    print(arm,rep,result['server_ns']/1e9,flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('arm',choices=['proofcache','cmp-router']); p.add_argument('rep',choices=['0','1','2','mem'])
    args=p.parse_args(); run(args.arm,args.rep)
