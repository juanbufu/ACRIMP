"""Descriptive Farcaster fresh72 replay of frozen three-way choices, not a timing benchmark."""
import csv
import gzip
import hashlib
import json
from collections import Counter, defaultdict, deque
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import bench, fresh72_replay, hybrid_engine, hybrid_farcaster4k
from screening.binding_workloads import page4k_index as ix, paper_pickle_bench
from screening.three_way import local

OUT = r.ROOT / "results/three-way-farcaster"


def run():
    path = fresh72_replay.INPUT
    manifest = json.loads(path.with_name("inputs.json").read_text())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest["input_sha256"]
    initial, events = fresh72_replay.load_trace(path)
    state = ix.Index(initial)
    initial_root = state.root.hex()
    current = dict(initial)
    book, view = hybrid_engine.PriceBook(initial, False), hybrid_farcaster4k.EditView(state)
    sessions, histories = {}, defaultdict(lambda: deque(maxlen=32))
    totals = {arm: Counter() for arm in ("auto", "A", "B")}
    digest = hashlib.sha256()
    rows = []
    edits_n = updates = key_reads = 0
    candidate, raw_payload = {}, local.payload

    def capture(method, *args):
        encoded = raw_payload(method, *args)
        candidate[method] = len(encoded)
        return encoded

    dispatch = SimpleNamespace(execute=partial(local.exchange, "auto"))
    with ix.codec(), patch.object(hybrid_engine, "adaptive_fused", dispatch):
        for row, who, edits in events:
            if edits:
                book.observe(edits, view)
                state.update(edits)
                edits_n += 1
                updates += len(edits)
                for k, v in edits:
                    if v:
                        current[k] = v
                    else:
                        current.pop(k, None)
                continue
            if who not in sessions:
                sessions[who] = dict(auto=hybrid_engine.Session("rent"),
                                     A=paper_pickle_bench.clients("compact-deep", None),
                                     B=paper_pickle_bench.clients("compact-deep", None))
            assert tuple(current.get(k, 0) for k in row.q) == row.truth
            digest.update(row.version()+bytes([len(row.q)]))
            for k, v in zip(row.q, row.truth):
                digest.update(k+v.to_bytes(8, "big"))
            key_reads += len(row.q)
            keys, scopes = set(row.q), {k[0] for k in row.q}
            history = histories[who]
            recent_keys = {k for old in history for k in old}
            exact = bool(keys & recent_keys)
            nearby = any(k not in keys and k[0] in scopes for k in recent_keys)
            recent_class = "exact" if exact else ("same_shard_only" if nearby else "neither")
            entry = dict(seq0=len(rows), ordinal1=len(rows)+1, position=row.version().hex(),
                         caller=who.hex(), keys=len(row.q), scopes=len(scopes),
                         recent32=recent_class, prev_exact=int(bool(history and keys.intersection(history[-1]))))
            history.append(row.q)
            for arm, session in sessions[who].items():
                if arm == "auto":
                    candidate.clear()
                    with patch.object(local, "payload", capture):
                        rec = session.query(row, state, book, r.DOMAIN)
                    peak = rec["peak_B"]
                    if rec["full_n"]:
                        choice = "C"
                    elif rec["local_skip_n"]:
                        choice = "skip"
                    else:
                        assert set(candidate) == {"A", "B"}
                        a, b = candidate["A"], candidate["B"]
                        choice = "B" if b < a else ("tie" if a == b else "A")
                        assert rec["b_n"] == int(choice == "B")
                    entry.update(choice=choice, a_body_B=candidate.get("A"), b_body_B=candidate.get("B"))
                else:
                    client, sender = session
                    state.sender, sender.state = sender, state
                    client.memo.begin(row.q)
                    rec = local.exchange(arm, row, client, sender, state, {})
                    peak = client.peak
                assert peak <= r.LIMIT
                total = totals[arm]
                total.update(request_B=rec["request_B"], reply_B=rec["reply_B"])
                total["peak_B"] = max(total["peak_B"], peak)
                entry[arm + "_wire_B"] = rec["request_B"] + rec["reply_B"]
            rows.append(entry)
    final = state.root.hex()
    assert ix.Index(current).root == state.root
    with (fresh72_replay.OUT / "controls-0.csv").open() as f:
        legacy = {rec["arm"]: rec for rec in csv.DictReader(f)}
    prev = legacy["compact-deep"]
    assert (len(rows), edits_n, updates, key_reads, digest.hexdigest(), len(sessions),
            len(initial), len(current)) == (
            manifest["queries"], manifest["write_groups"], manifest["key_writes"],
            manifest["key_reads"], manifest["read_answers_sha256"], manifest["callers"],
            manifest["initial_members"], manifest["final_members"])
    assert (initial_root, final) == (prev["initial_root"], prev["final_root"])
    assert sum(e["B_wire_B"] for e in rows) == int(prev["bytes"]) - sum(e["scopes"] for e in rows)
    with gzip.open(fresh72_replay.OUT / "controls-0-queries.csv.gz", "rt") as f:
        for old in csv.DictReader(f):
            if old["arm"] == "compact-deep":
                e = rows[int(old["seq"])]
                assert e["position"] == old["position"]
                assert e["B_wire_B"] == int(old["request_B"]) + int(old["reply_B"]) - e["scopes"]
    groups = defaultdict(Counter)
    for e in rows:
        for name in ("all", "multi" if e["keys"] > 1 else "single", e["recent32"]):
            groups[name][e["choice"]] += 1
    for total in totals.values():
        total["bytes"] = total["request_B"] + total["reply_B"]
    report = dict(source=str(path), window=[manifest["start_utc"], manifest["end_exclusive_utc"]],
                  initial_root=initial_root, final_root=final, answers=digest.hexdigest(), queries=len(rows),
                  keys=key_reads, write_groups=edits_n, writes=updates, callers=len(sessions),
                  initial_members=len(initial), final_members=len(current), totals=totals, choices=groups,
                  legacy_B_wire_B=int(prev["bytes"]),
                  interpretation="seq0 matches old zero-based seq; ordinal1 is one-based. Recent means last 32 calls by same caller. skip chooses A by tie without transmitting a proof body. Single trusted-root index updates are shared, all methods verify every query. CPU not measured.")
    OUT.mkdir(parents=True, exist_ok=True)
    bench.write_csv(OUT/"choices.csv.gz", rows, compressed=True)
    (OUT/"summary.json").write_text(json.dumps(report, indent=2)+"\n")
    print(json.dumps(report, indent=2))
    print([e for e in rows if e["seq0"] in (3629,3630,3635,3636)])


if __name__ == "__main__":
    run()
