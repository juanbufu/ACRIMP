"""From the repository root: PYTHONPATH=. python3 results/authentikit/replay.py --rep 1 2 3."""
import argparse
import csv
import ctypes
import gzip
import json
import resource
import struct
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from hashlib import file_digest, sha256
from pathlib import Path
from time import process_time_ns

import adapter as ad
from native.bridge import Native
from screening.daily_binding import replay as r
from screening.binding_workloads import fresh72_replay, hybrid_engine as engine, hybrid_farcaster4k as common, page4k_index as ix

HERE=Path(__file__).resolve().parent
TRACE=r.ROOT/'work/cache-lifetime/inputs.tsv'
ARMS=('proofcache',ad.SPECIAL,ad.BUF)

def children_ns():
    u=resource.getrusage(resource.RUSAGE_CHILDREN)
    return round((u.ru_utime+u.ru_stime)*1e9)

def child_clock(native):
    if not native:return lambda:0
    if sys.platform!='darwin':return lambda:native.cpu_ns
    # Darwin ri_user_time and ri_system_time are MACH TICKS on arm64.
    # Convert them before adding to Python's process_time_ns.
    info=(ctypes.c_uint32*2)()
    assert ctypes.CDLL(None).mach_timebase_info(ctypes.byref(info))==0
    numer,denom=info
    get=ctypes.CDLL('/usr/lib/libproc.dylib').proc_pid_rusage
    buf=ctypes.create_string_buffer(2048)
    def clock():
        if get(native.p.pid,2,ctypes.byref(buf))!=0:raise OSError('child CPU sampling failed')
        return sum(struct.unpack_from('=QQ',buf,16))*numer//denom
    return clock

def run(mapping,events,m,arm,out,rep,smoke=0):
    ident=arm+'-1d-queries.csv.gz'
    phases=defaultdict(Counter); stats=defaultdict(Counter)
    out.mkdir(parents=True,exist_ok=True)
    child_before=children_ns()
    with ExitStack() as stack:
        stack.enter_context(ix.codec())
        raw=csv.writer(stack.enter_context(gzip.open(out/(ident+'.tmp'),'wt',compresslevel=1,newline='')))
        raw.writerow(('seq','block','caller','type','day','cold','request_B','reply_B','query_cpu_ns','parent_cpu_ns','child_cpu_ns','cache_B'))
        native=None
        if arm!='proofcache':
            t=process_time_ns()
            native=Native(buffered=arm==ad.BUF)
            stack.callback(native.close)
            native.raw_B=native.top_B=0
            stack.enter_context(ad.bindings(arm,native))
            phases['setup']['parent']+=process_time_ns()-t
        child=child_clock(native)
        def start():return child(),process_time_ns()
        def stop(t,phase):
            p=process_time_ns()-t[1]
            c=child()-t[0]
            if min(p,c)<0:raise RuntimeError('nonmonotonic CPU clock')
            phases[phase]['parent']+=p; phases[phase]['child']+=c
            return p,c
        t=start()
        state=ad.NativeIndex(mapping,native) if native else ix.Index(mapping)
        stop(t,'build')
        t=start();book=engine.PriceBook(mapping,False);view=common.EditView(state)
        sessions={};history={};stop(t,'setup')
        digest,truth,wire=sha256(),sha256(),sha256()
        seq=writes=epoch=purges=peak=full=0
        for row,who,edits in events:
            if edits:
                t=start()
                book.observe(edits,view);state.update(edits)
                stop(t,'update');writes+=1;continue
            day=(row.b-m['block_start'])//43200
            if day!=epoch:
                t=start()
                sessions.clear();state.sender=None
                if arm==ad.BUF:native.drop_all_buf()
                epoch=day;purges+=1;stop(t,'reset')
            old=history.get(who)
            cat=('first' if old is None else 'multi' if len(old)!=1 or len(row.q)!=1 else 'repeat' if old==row.q else 'switch')
            history[who]=row.q
            cold=who not in sessions
            if cold:
                t=start();sessions[who]=engine.Session('rent',r.LIMIT);stop(t,'setup')
            sess=sessions[who]
            t=start();rec=sess.query(row,state,book,r.DOMAIN);p,c=stop(t,'query')
            full+=rec['full_n']
            size=rec['peak_B']
            if arm==ad.BUF:
                sid=sess.deep[0].memo.session
                assert native.entries.get(sid)==native.rx_entries.get(sid)
                size+=native.buf_bytes(sid)
            assert size<=r.LIMIT and full==0
            req,resp=rec['request_B'],rec['reply_B']
            peak=max(peak,size);seq+=1
            for k in ('all',cat):
                stats[k].update(queries=1,cold=int(cold),request_B=req,reply_B=resp,query_ns=p+c,parent_ns=p,child_ns=c)
            raw.writerow((seq,row.b,who.hex(),cat,day,int(cold),req,resp,p+c,p,c,size))
            # execute() already checked the returned tuple against row.truth; read
            # directly from this verifier's committed answer cache (bounded; only
            # simultaneous collisions in a batch fall back to its verified tuple).
            verified=tuple(int(x[2]) if (x:=sess.deep[0].cell(k)) is not None else expected for k,expected in zip(row.q,row.truth,strict=True))
            assert verified==row.truth
            digest.update(row.version()+state.root+b''.join(v.to_bytes(32,'big') for v in verified))
            truth.update(row.version()+bytes([len(row.q)]))
            for k,v in zip(row.q,verified,strict=True):truth.update(k+v.to_bytes(8,'big'))
            wire.update(req.to_bytes(4,'big')+resp.to_bytes(4,'big'))
            if smoke and seq==smoke:break
    (out/(ident+'.tmp')).replace(out/ident)
    child_full=children_ns()-child_before
    parent=sum(v['parent'] for v in phases.values());inner=sum(v['child'] for v in phases.values())
    # Gross reaped child CPU (incl. startup, serialization, IO, exit); never
    # add child sampling to that number. Parent excludes trace IO and auditing.
    outdata=dict(arm=arm,ttl=1,rep=rep,purges=purges,writes=writes,peak_B=peak,full=full,root=state.root.hex(),roots_answers_sha256=digest.hexdigest(),read_answers_sha256=truth.hexdigest(),wire_sha256=wire.hexdigest(),total_ns=parent+child_full,parent_measured_ns=parent,child_reaped_ns=child_full,child_measured_ns=inner,child_author_command_ns=native.cpu_ns if native else 0,phase_ns=phases,stats=stats)
    if native:outdata.update(raw_author_objects_B=native.raw_B,encoded_top_payload_B=native.top_B,native_cache_capacity_B=native.available if arm==ad.BUF else 0,native_cache_peak_B=native.peak_buf_B,native_evicted_entries=native.evictions)
    if not smoke:
        assert (seq,writes,purges,truth.hexdigest())==(m['queries'],m['write_groups'],29,m['read_answers_sha256'])
        if native:
            oracle=json.loads((HERE/'root-oracle.json').read_text())
            assert (digest.hexdigest(),state.root.hex())==(oracle['native_roots_answers_sha256'],oracle['final_native_root'])
        else:
            reference=json.loads((HERE.parent/'cache-lifetime/outputs/proofcache-1d-r0.json').read_text())
            for k in ('wire_sha256','root','roots_answers_sha256'):assert outdata[k]==reference[k]
    (out/(arm+'.json')).write_text(json.dumps(outdata,indent=1)+'\n')
    print(f'{arm} rep={rep}: verified {seq} reads; {writes} updates',flush=True)

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--rep',type=int,nargs='+',choices=(1,2,3),default=[1,2,3])
    a.add_argument('--smoke',type=int,default=0)
    a.add_argument('--dest',type=Path,default=HERE/'outputs')
    args=a.parse_args()
    if args.smoke and args.dest==HERE/'outputs':a.error('use separate smoke destination')
    m=json.loads((HERE.parent/'cache-lifetime/data-manifest.json').read_text())
    with TRACE.open('rb') as f: assert file_digest(f,'sha256').hexdigest()==m['input_sha256']
    mapping,events=fresh72_replay.load_trace(TRACE)
    for rep in args.rep:
        arms=ARMS[rep-1:]+ARMS[:rep-1]
        for arm in arms:run(mapping,events,m,arm,args.dest/f'pair-{rep}',rep,args.smoke)
