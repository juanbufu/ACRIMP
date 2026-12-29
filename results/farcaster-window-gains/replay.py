"""From the repository root: PYTHONPATH=. .venv/bin/python results/farcaster-window-gains/replay.py"""
import csv
import gzip
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import adaptive_fused as fused, fresh72_replay as fresh, fresh_miller
from screening.binding_workloads import hybrid_farcaster4k as common, miller_six, page4k_index as ix, pickle_port

OUT = Path(__file__).resolve().parent
DEEP = "compact-deep"
ARMS = (DEEP, "compact-leaf", "pickle-demand", fresh_miller.MILLER)


def prepare(arm, publisher):
    pair = fresh_miller.setup(arm) if arm == fresh_miller.MILLER else common.setup(arm,publisher)
    sender = pair[1]
    original = sender.encode
    stats = Counter()

    def inspect(raw, point=False, dry=False):
        packet = original(raw,point,dry)
        assert not dry
        part = "point" if point else "directory"
        stats[part+"_frames"] += 1
        stats[part+"_B"] += len(packet)
        return packet

    sender.encode = inspect
    return pair,stats


def run():
    manifest = json.loads(fresh.INPUT.with_name("inputs.json").read_text())
    assert sha256(fresh.INPUT.read_bytes()).hexdigest() == manifest["input_sha256"]
    mapping, events = fresh.load_trace(fresh.INPUT)
    state = ix.Index(mapping)
    root0 = state.root.hex()
    publisher = pickle_port.Publisher()
    sessions, totals = {}, {a:Counter() for a in ARMS}
    results = {a:Counter() for a in ARMS[1:]}
    answers = sha256()
    index = writes = count_keys = 0
    prefix_sum = Counter()
    columns = ("request_B","reply_B","total_B","point_B","point_frames","directory_B","directory_frames")
    file = OUT/"matched.csv.gz"
    tmp = OUT/"matched.partial.gz"
    with ix.codec(), patch.object(fused,"consume",miller_six.consume_checkpoint), \
            gzip.open(tmp,"wt",newline="",compresslevel=3) as output, \
            gzip.open(fresh.OUT/"controls-0-queries.csv.gz","rt") as frozen:
        reference = csv.DictReader(frozen)
        writer = csv.writer(output)
        writer.writerow(["ordinal1","position","block","caller","keys","scopes","root",*(
            arm+"_"+col for arm in ARMS for col in columns),*("deep_save_vs_"+arm+"_B" for arm in ARMS[1:])])
        for row,who,edits in events:
            if edits:
                state.update(edits)
                publisher.update(state,edits)
                for k,v in edits:
                    if v: mapping[k]=v
                    else: mapping.pop(k,None)
                writes+=1
                continue
            assert tuple(mapping.get(k,0) for k in row.q)==row.truth
            answers.update(row.version()+bytes([len(row.q)]))
            for k,v in zip(row.q,row.truth,strict=True):
                answers.update(k+v.to_bytes(8,"big"))
            count_keys+=len(row.q)
            expected = {v["arm"]:v for v in (next(reference) for _ in range(3))}
            assert set(expected)==set(ARMS)-{"pickle-demand"}
            if who not in sessions:
                sessions[who]={arm:prepare(arm,publisher) for arm in ARMS}
            obs={}
            for arm in ARMS:
                pair,stats = sessions[who][arm]
                stats.clear()
                rec,_ = common.exchange(arm,pair,who,row,state,None,publisher)
                if arm in expected:
                    ref = expected[arm]
                    assert (index,row.version().hex(),who.hex(),rec["request_B"],rec["reply_B"]) == (
                        int(ref["seq"]),ref["position"],ref["caller"],int(ref["request_B"]),int(ref["reply_B"]))
                stats.update(request_B=rec["request_B"],reply_B=rec["reply_B"],total_B=rec["request_B"]+rec["reply_B"])
                assert stats["directory_frames"] in (0,1)
                if not stats["directory_frames"]: assert not stats["point_frames"]
                persistent = fresh_miller.persistent(pair[0])
                assert persistent<=r.LIMIT
                totals[arm].update(stats)
                totals[arm]["peak_B"]=max(totals[arm]["peak_B"],persistent)
                obs[arm]=stats.copy()
            for k in ("request_B","point_B","point_frames","directory_frames"):
                assert len({obs[a][k] for a in ARMS})==1
            savings=[]
            for arm in ARMS[1:]:
                diff=obs[arm]["total_B"]-obs[DEEP]["total_B"]
                assert diff==obs[arm]["directory_B"]-obs[DEEP]["directory_B"]
                group="saved" if diff>0 else "extra" if diff<0 else "equal"
                results[arm][group+"_n"]+=1
                results[arm][group+"_B"]+=abs(diff)
                savings.append(diff)
            if index+1 in (3630,3636):
                for arm in ARMS: prefix_sum[index+1,arm]=obs[arm]["total_B"]
            writer.writerow([index+1,row.version().hex(),row.b,who.hex(),len(row.q),len({k[0] for k in row.q}),
                state.root.hex(),*(obs[arm][k] for arm in ARMS for k in columns),*savings])
            index+=1
        assert next(reference,None) is None
    assert (len(mapping),index,writes,count_keys,len(sessions),answers.hexdigest())==(
        manifest["final_members"],manifest["queries"],manifest["write_groups"],manifest["key_reads"],
        manifest["callers"],manifest["read_answers_sha256"])
    assert state.root == ix.Index(mapping).root
    with (fresh.OUT/"controls-summary.csv").open() as f:
        for ref in csv.DictReader(f):
            assert (root0,state.root.hex())==(ref["initial_root"],ref["final_root"])
            for a,b in (("request_B","request_B"),("reply_B","reply_B"),("total_B","bytes"),("peak_B","peak_B")):
                assert totals[ref["arm"]][a]==int(ref[b])
    pair_file = r.ROOT/"results/farcaster-pair/wire.csv"
    with pair_file.open() as f:
        for v in csv.DictReader(f):
            assert prefix_sum[int(v["ordinal1"]),v["arm"]] == int(v["total_B"])
    output=[]
    for arm in ARMS:
        t = totals[arm]
        comp = results.get(arm, Counter(equal_n=index))
        net=comp["saved_B"]-comp["extra_B"]
        assert comp["saved_n"]+comp["equal_n"]+comp["extra_n"]==index
        assert net==t["total_B"]-totals[DEEP]["total_B"]
        output.append(dict(arm=arm,request_B=t["request_B"],reply_B=t["reply_B"],total_B=t["total_B"],
            point_B=t["point_B"],directory_B=t["directory_B"],peak_B=t["peak_B"],proof_queries=t["directory_frames"],
            saved_n=comp["saved_n"],extra_n=comp["extra_n"],equal_n=comp["equal_n"],
            gross_saved_B=comp["saved_B"],gross_extra_B=comp["extra_B"],net_saved_B=net,saved_pct=100*net/t["total_B"]))
    tmp.replace(file)
    with (OUT/"totals.csv").open("w") as f:
        writer=csv.DictWriter(f,fieldnames=output[0]);writer.writeheader();writer.writerows(output)
    (OUT/"checks.json").write_text(json.dumps(dict(input_sha256=manifest["input_sha256"],initial_root=root0,
        final_root=state.root.hex(),answers_sha256=answers.hexdigest(),queries=index,keys=count_keys,
        writes=writes,sessions=len(sessions),limit_B=r.LIMIT,all_answers_verified=True,
        all_three_frozen_arms_match_every_request_and_reply=True,all_four_pair_samples_match=True,
        all_savings_exactly_directory_payload_deltas=True,pickle_max_shared_witness_positions=publisher.max_positions,
        pickle_issued_digest_B_publisher_internal=publisher.issued_B,pickle_updated_digest_B_publisher_internal=publisher.patch_B,
        matched_uncompressed_csv_sha256=sha256(gzip.decompress(file.read_bytes())).hexdigest()),indent=2)+"\n")
    print((OUT/"totals.csv").read_text())


if __name__=="__main__":
    run()
