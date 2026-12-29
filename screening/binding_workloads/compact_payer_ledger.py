"""Attribute the frozen payer result by paired query mode and purchase cohort."""
import csv
from collections import Counter, defaultdict
from unittest.mock import patch

from . import bench, compact_router as replay

OUT = replay.OUT
ARMS = ("proofcache", "cmp-router")


def capture(arm, initial, events, reference):
    records = []
    query = replay.hybrid_engine.Session.query

    def observed(session, row, state, book, domain):
        result = query(session, row, state, book, domain)
        mode = "local"
        if result["full_n"]:
            mode = ("purchase" if result["enter_n"] else
                    "snapshot" if result["snapshot_n"] else
                    "delta" if result["delta_n"] else "unchanged")
        records.append((row.version(), mode, result["request_B"], result["reply_B"]))
        return result

    with patch.object(replay.hybrid_engine.Session, "query", observed):
        current = replay.run("payer", arm, 0, initial, events, reference)
    with (OUT / "router-payer.csv").open() as src:
        baseline = next(r for r in csv.DictReader(src) if r["arm"] == arm)
    for key in ("queries", "updates", "sessions", "request_B", "reply_B", "peak_B", "enter_n", "full_n"):
        assert current[key] == int(baseline[key])
    assert current["final_root"] == baseline["final_root"]
    return records


def main():
    initial, events = replay.inputs("payer")
    reference = replay.reference("payer")
    reads = [(r.version(), who) for r,who,_ in events if r and r.q]
    traces = [capture(a, initial, events, reference) for a in ARMS]
    payer_stats = defaultdict(Counter)
    stage = defaultdict(Counter)
    for seq, ((pos, who), pc, cmp) in enumerate(zip(reads, *traces, strict=True), 1):
        assert pos == pc[0] == cmp[0]
        stats = payer_stats[who]
        stats["reads"] += 1
        for method, (p,m,req,res) in zip(("pc","cmp"), (pc, cmp), strict=True):
            stats[method+"_B"] += req + res
            if m == "purchase":
                assert not stats[method+"_buy_in_payer"]
                stats[method+"_buy_in_payer"] = stats["reads"]
                stats[method+"_buy_global"] = seq
        c = stage[pc[1],cmp[1]]
        c["queries"] += 1
        c["pc_B"] += pc[2]+pc[3]
        c["cmp_B"] += cmp[2]+cmp[3]

    cohort = defaultdict(Counter)
    per_payer=[]
    for who, c in sorted(payer_stats.items()):
        pc,cmp = c["pc_buy_in_payer"],c["cmp_buy_in_payer"]
        group = ("neither" if not(pc or cmp) else "pc only" if not cmp else "cmp only" if not pc
                 else "both: pc earlier" if pc<cmp else "both: same" if pc==cmp else "both: cmp earlier")
        cohort[group].update(payers=1,queries=c["reads"],pc_B=c["pc_B"],cmp_B=c["cmp_B"])
        per_payer.append(dict(payer=who,group=group,**c,delta_B=c["pc_B"]-c["cmp_B"]))
    bench.write_csv(OUT/"payer-session-ledger.csv",per_payer)
    modes=[dict(pc_mode=m,cmp_mode=n,**c,delta_B=c["pc_B"]-c["cmp_B"]) for (m,n),c in sorted(stage.items())]
    coarse=defaultdict(Counter)
    for row in modes:
        coarse[row['pc_mode']!="local",row['cmp_mode']!="local"].update(
            {k:row[k] for k in ('queries','pc_B','cmp_B','delta_B')})
    blocks=[dict(pc=m,cmp=n,**c) for (m,n),c in sorted(coarse.items())]
    groups=[dict(group=k,**c,delta_B=c["pc_B"]-c["cmp_B"]) for k,c in sorted(cohort.items())]
    for rows in [blocks, groups, modes]:
        assert sum(r["queries"] for r in rows)==20354 and sum(r["delta_B"] for r in rows)==26843
    bench.write_csv(OUT/"payer-mode-ledger.csv",modes)
    bench.write_csv(OUT/"payer-cohort-ledger.csv",groups)
    print(blocks, groups, modes, sep="\n")


if __name__=="__main__":
    main()
