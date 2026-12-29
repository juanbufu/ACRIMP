"""Three cold repetitions on the registered 72 h holdout for the encoding audit."""
import csv
import gzip
import json
from collections import Counter
from hashlib import sha256
from statistics import median
from time import monotonic, process_time_ns

from . import compact_audit as audit, fresh72_replay as fresh, page4k_index as ix
from screening.daily_binding import replay as r

OUT = r.ROOT/"results/compact-audit"


def replay(initial, events, arm, fields, first):
    t = process_time_ns()
    state = ix.Index(initial)
    build = process_time_ns()-t
    setup = query = update = peak = 0
    sessions, stats = {}, Counter()
    root_answers = sha256()
    hashes = sha256()
    wall = monotonic()
    with ix.codec():
        for item, who, edits in events:
            if edits:
                t = process_time_ns()
                state.update(edits)
                update += process_time_ns()-t
                stats["writes"] += 1
                continue
            if who not in sessions:
                t = process_time_ns()
                sessions[who] = audit.setup(arm)
                setup += process_time_ns()-t
            t = process_time_ns()
            rec, this_peak = audit.exchange(arm,sessions[who],item,state)
            query += process_time_ns()-t
            req, reply = rec["request_B"],rec["reply_B"]
            seq = stats["queries"]
            if first:
                fields[seq][arm] = (req,reply)
            else:
                assert fields[seq][arm] == (req,reply)
            hashes.update(req.to_bytes(4,"big")+reply.to_bytes(4,"big"))
            root_answers.update(item.version()+state.root+b"".join(v.to_bytes(32,"big") for v in item.truth))
            stats.update(queries=1, keys=len(item.q), multi=int(len(item.q)>1),request_B=req,reply_B=reply)
            peak = max(peak,this_peak)
    assert stats["queries"] == 36531 and stats["writes"] == 8559 and peak <= r.LIMIT
    return dict(arm=arm, **stats, sessions=len(sessions), bytes=stats["request_B"]+stats["reply_B"],
                peak_B=peak, build_ns=build,setup_ns=setup,update_ns=update,query_ns=query,
                total_ns=build+setup+query+update, replay_wall_s=monotonic()-wall,
                wire_lengths_sha256=hashes.hexdigest(),roots_answers_sha256=root_answers.hexdigest(),
                final_root=state.root.hex())


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    t0=monotonic()
    initial,events = fresh.load_trace(fresh.INPUT)
    parse_s=monotonic()-t0
    fields=[{} for e in events if e[0] is not None]
    rows=[]
    for rep in range(3):
        arms=audit.ARMS[2*rep:]+audit.ARMS[:2*rep]
        for order,arm in enumerate(arms):
            rec=dict(rep=rep,order=order,**replay(initial,events,arm,fields,rep==0))
            rows.append(rec)
            print(rep,arm,rec["bytes"],round(rec["total_ns"]/1e9,3),flush=True)
        with (OUT/"farcaster-runs.csv").open("w") as fp:
            writer=csv.DictWriter(fp,fieldnames=rows[0]); writer.writeheader(); writer.writerows(rows)
    assert len({r["roots_answers_sha256"] for r in rows})==1
    assert len({r["final_root"] for r in rows})==1
    assert next(r["bytes"] for r in rows if r["arm"]=="compact-deep")==11930398
    keys=[len(row.q) for row,who,edits in events if row is not None]
    with gzip.open(OUT/"farcaster-queries.csv.gz","wt",compresslevel=5) as fp:
        writer=csv.writer(fp)
        writer.writerow(["seq","keys",*(arm+"_"+k for arm in audit.ARMS for k in ("request_B","reply_B"))])
        for i,f in enumerate(fields):
            if keys[i]==1:
                assert f["paths"]==f["batch"]
            writer.writerow([i+1,keys[i],*(v for arm in audit.ARMS for v in f[arm])])
    timings={"parse_s":parse_s,"initial_records":len(initial),"full_job_wall_s":monotonic()-t0,
             "cpu_medians_s":{a:median(r["total_ns"] for r in rows if r["arm"]==a)/1e9 for a in audit.ARMS}}
    (OUT/"farcaster-timing.json").write_text(json.dumps(timings,indent=2)+"\n")


if __name__=="__main__":
    main()
