"""Recreate the new-pool reserve-read pilot using DuckDB and the ACRIMP replay.

From the repository root:
    PYTHONPATH=. uv run --no-project --with duckdb==2.0.0 --with numpy python -B results/uniswap-v2-swaps/replay.py > /tmp/uniswap-swaps-result.json
The default input is work/real-chain/day.logs.parquet; a different local copy
can be passed as the first argument. The public source is in the resulting JSON.

Population fixed before measuring bytes: all pools the canonical Ethereum V2
factory created on 2025-06-01 UTC, all successful swaps at these pools that
day, all creation and Sync writes. Pair.swap reads the two previous uint112
reserves internally before _update emits Sync and then Swap(msg.sender,...).
The lookup key is the pool address. A verifier session represents Swap.sender
(the immediate caller of swap), with its own cold cache. The cross-pool
directory and cached sessions are experimental; these are observed executions
with derived reserve reads, not observed RPC getReserves calls.

Strict order keeps every write but excludes reads in transactions with writes
to multiple cohort pools. Nested cross-pool calls can make receipt completion
order differ from read order within those transactions. The sensitivity replay
serializes each read immediately before its own Sync. One positive integer
represents (reserve0, reserve1): 1 + (reserve0 << 112) + reserve1. The offset
reserves zero for an absent pool. An existing, unfunded pool stores 1.
"""
import json
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

import duckdb

from screening.binding_workloads import adaptive_directory, adaptive_fused, compact_audit, cross_service_confirmation as bench
from screening.binding_workloads import fresh72_reuse, hybrid_farcaster4k, miller_six, page4k_index
from screening.daily_binding import auth, replay as directory

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2025-06-01/part-00000-b650fcbd-aaea-4b65-bc44-bcf4e43cd597-c000.snappy.parquet"
FACTORY = "0x5c69bee701ef814a2b6a3edd4b1652cb9cc5aa6f"
CREATE = "0x0d3648bd0f6ba80134a33ba9275ac585d9d315f0ad8355cddefde31afa28d0e9"
SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
SWAP = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
NAME = "univ2-reserves"
ARMS = ("compact-deep", "compact-leaf")


def words(data):
    assert data.startswith("0x") and (len(data) - 2) % 64 == 0
    return [int(data[i:i + 64], 16) for i in range(2, len(data), 64)]


def packed(reserves):
    return 1 + (reserves[0] << 112) + reserves[1]


def extract(source):
    with duckdb.connect() as db:
        def logs(where, params):
            select = "SELECT block_number,transaction_index,log_index,address,topics,data,date FROM read_parquet(?) WHERE "
            return db.execute(select + where + " ORDER BY 1,2,3", [str(source), *params]).fetchall()
        births = {}
        ordinal = []
        for b, t, log, _, topics, data, day in logs("address=? AND topics[1]=?", [FACTORY, CREATE]):
            pool, n = words(data)
            key = f"0x{pool:040x}"
            assert len(topics) == 3 and len(key) == 42 and key not in births and day == "2025-06-01"
            births[key] = (b, t, log)
            ordinal.append(n)
        assert ordinal == list(range(ordinal[0], ordinal[-1]+1))
        events = logs("address IN (SELECT unnest(?)) AND topics[1] IN (?,?)", [list(births), SYNC, SWAP])

    state, swaps = {}, {}
    writes_in_tx = defaultdict(set)
    timeline = []
    for pool, pos in births.items():
        timeline.append((pos, pool, (0, 0), True))
        writes_in_tx[pos[:2]].add(pool)
    for b, t, log, pool, topics, data, day in events:
        pos = (b, t, log)
        assert day == "2025-06-01" and births[pool] < pos
        if topics[0] == SWAP:
            amounts = words(data)
            assert len(topics) == 3 and len(amounts) == 4
            sender = "0x" + topics[1][-40:]
            swaps[(b, t, log - 1, pool)] = sender, amounts
        else:
            reserve = tuple(words(data))
            assert topics == [SYNC] and len(reserve) == 2 and all(x < 2**112 for x in reserve)
            timeline.append((pos, pool, reserve, False))
            writes_in_tx[pos[:2]].add(pool)

    records = []
    ambiguous = set()
    synced = set()
    for pos, pool, new, creation in sorted(timeline):
        assert creation == (pool not in state)
        if (*pos, pool) in swaps:
            sender, (in0, in1, out0, out1) = swaps.pop((*pos, pool))
            old = state[pool]
            assert out0 < old[0] and out1 < old[1]
            # Cross-check previous reserves with the deployed pair's amountIn equations.
            assert (in0, in1) == tuple(max(0, n - (o - out)) for o, n, out in zip(old, new, (out0, out1), strict=True))
            records.append((pos, pool[2:], packed(old), sender))
            if len(writes_in_tx[pos[:2]]) > 1:
                ambiguous.add(pos[:2])
        records.append((pos, pool[2:], packed(new), None))
        state[pool] = new
        if not creation:
            synced.add(pool)
    assert not swaps
    with source.open("rb") as raw:
        source_hash = file_digest(raw, "sha256").hexdigest()
    return records, ambiguous, dict(source_url=SOURCE, source_sha256=source_hash, factory=FACTORY,
        creation_ordinals=[ordinal[0], ordinal[-1]], pools=len(births), pools_with_sync=len(synced),
        syncs=len(timeline)-len(births), all_map_updates=len(timeline), multipool_transactions_with_swaps=len(ambiguous))


def write_trace(path, records, excluded):
    last = {}
    with path.open("w") as target:
        for pos, pool, value, sender in records:
            if sender is None:
                target.write(f"W\t{pool}={value}\n")
            elif pos[:2] not in excluded:
                label = "first" if sender not in last else ("repeat" if last[sender] == pool else "switch")
                target.write(f"Q\t{directory.POS.pack(*pos).hex()}\t{sender}\t{label}\t{pool}={value}\n")
                last[sender] = pool


def measure(path, *, include_compact=False):
    args = SimpleNamespace(input=path, name=NAME, key_bytes=20, value_bytes=29, slot_offset=18)
    runs = {}
    for arm in ARMS:
        args.arm = arm
        runs[arm] = bench.run_arm(args)
    deep, leaf = runs.values()
    if include_compact:
        def compact_exchange(arm, session, who, row, state, book, publisher):
            return compact_audit.exchange(arm, session, row, state)
        args.arm = "batch-cache"
        with patch.object(hybrid_farcaster4k, "setup", lambda arm, publisher: compact_audit.setup(arm)), \
             patch.object(hybrid_farcaster4k, "exchange", compact_exchange):
            compact = bench.run_arm(args)
        runs["batch-cache"] = compact
    for field in ("position_roots", "answer_sha256", "input_sha256", "final_root", "clients", "queries", "writes"):
        assert len({run[field] for run in runs.values()}) == 1
    rows = {}
    for label in ("all", "switch", "repeat", "first"):
        d, l = (run["groups"][label] for run in (deep, leaf))
        assert d["queries"] == l["queries"]
        a, b = (g["request_B"] + g["reply_B"] for g in (d, l))
        rows[label] = dict(queries=d["queries"], acrimp_B=a, strong_leaf_B=b, saved_B=b-a)
        if include_compact:
            group = compact["groups"][label]
            assert group["queries"] == d["queries"]
            total = group["request_B"] + group["reply_B"]
            rows[label].update(cached_compact_B=total, acrimp_extra_vs_compact_B=a-total,
                               acrimp_extra_vs_compact_pct=round(100*(a-total)/total, 4))
    result = dict(input_sha256=deep["input_sha256"], queries=deep["queries"], clients=deep["clients"],
                answer_sha256=deep["answer_sha256"], position_roots_sha256=deep["position_roots"],
                peak_verifier_cache_B=[deep["groups"]["all"]["peak_B"],leaf["groups"]["all"]["peak_B"]], groups=rows)
    if include_compact:
        result["cached_compact_configuration"] = dict(
            implementation="screening/binding_workloads/compact_audit.py, setup/exchange with arm=batch-cache",
            scope="Local cached compact multiproof, same ordered pages, caller-isolated 1 MiB cache, cold start, snapshot disabled for all arms. Traffic includes requests and replies.",
            request_B=compact["groups"]["all"]["request_B"], reply_B=compact["groups"]["all"]["reply_B"],
            peak_verifier_cache_B=compact["groups"]["all"]["peak_B"],
            wire_sizes_sha256=compact["wire_sizes_sha256"])
    return result


def attribute(path, measurements):
    hist = fresh72_reuse.History()
    counters, frames, sessions = defaultdict(Counter), {}, {}
    epochs = [0] * 512
    with ExitStack() as stack:
        stack.enter_context(page4k_index.codec())
        stack.enter_context(patch.object(auth, "VALUE_BYTES", 29))
        stack.enter_context(patch.object(directory, "DOMAIN", ("proofcache-cross-service-v1/"+NAME).encode()))
        initial, events = bench.read_trace(path)
        index = page4k_index.Index(initial)
        execute = adaptive_fused.execute
        def measured(row, client, sender, state, history):
            encode = sender.encode
            def count_packet(raw, point=False, dry=False):
                packet = encode(raw, point, dry)
                if not point and not dry:
                    n = len(miller_six.parse_corrections(packet, sender.scopes))
                    cost[sender.mode].update(digests=n, metadata_B=len(packet)-32*n)
                return packet
            with patch.object(sender, "encode", count_packet):
                result = execute(row, client, sender, state, history)
            cost[sender.mode]["request_B"] += result["request_B"]
            return result
        stack.enter_context(patch.object(adaptive_fused, "execute", measured))
        for row, who, label, edits in events:
            if edits:
                ancestors = set()
                for key, _ in edits:
                    n = 256 + key[0]
                    while n and n not in ancestors:
                        ancestors.add(n)
                        n //= 2
                old = {n: adaptive_directory.current(index, n) for n in ancestors}
                index.update(edits)
                for n in ancestors:
                    epochs[n] += old[n] != adaptive_directory.current(index, n)
                continue
            seq = len(frames) + 1
            frames[seq] = who, row.q, label
            if who not in sessions:
                sessions[who] = [hybrid_farcaster4k.setup(arm, None) for arm in ARMS]
            cost = defaultdict(Counter)
            deep, leaf = hist.exchange(row, who.encode(), index, *sessions[who], seq, epochs)
            saved = leaf - deep
            d, l = cost["deep"], cost["leaf"]
            payload = 32 * (l["digests"] - d["digests"])
            meta = l["metadata_B"] - d["metadata_B"]
            assert d["request_B"] == l["request_B"] and saved == payload + meta
            for group in ("all", label):
                counters[group].update(queries=1, acrimp_B=deep, strong_leaf_B=leaf, payload_saved_B=payload,
                    metadata_saved_B=meta, transmitted_digest_difference=l["digests"]-d["digests"],
                    gross_saved_B=max(0, saved), gross_extra_B=max(0, -saved),
                    cheaper=int(saved>0), dearer=int(saved<0), equal=int(saved==0))
    for label, sums in counters.items():
        for name in ("queries", "acrimp_B", "strong_leaf_B"):
            assert sums[name] == measurements["groups"][label][name]
        assert sums["gross_saved_B"] - sums["gross_extra_B"] == measurements["groups"][label]["saved_B"]
    direct = [a for a in hist.assets if a["first_direct"]]
    assert all(frames[a["seq"]][0] == frames[a["first_direct"]][0] for a in direct)
    return dict(groups=counters, selected_internal_descendants=len(hist.assets), first_direct_reuses=len(direct),
        queries_with_first_direct_reuse=len({a["first_direct"] for a in direct}),
        selections_without_direct_reuse=len(hist.assets)-len(direct),
        first_reuses_on_switch=sum(frames[a["first_direct"]][2] == "switch" for a in direct),
        first_reuses_on_different_pool=sum(frames[a["seq"]][1] != frames[a["first_direct"]][1] for a in direct),
        leaf_already_had_at_first_direct=sum(a["leaf_already_has"] for a in direct))


if __name__ == "__main__":
    source = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/"work/real-chain/day.logs.parquet"
    records, ambiguous, metadata = extract(source)
    with TemporaryDirectory() as tmp:
        path = Path(tmp)/"input.tsv"
        write_trace(path, records, ambiguous)
        strict = measure(path, include_compact=True)
        strict["mechanism_accounting"] = attribute(path, strict)
        write_trace(path, records, set())
        complete = measure(path)
    print(json.dumps(dict(workload=metadata, method="Local proofs, snapshot disabled, 1 MiB per direct swap caller; one UTC day, cold start.",
        definition="A query is the two old uint112 pool reserves read inside a successful swap and inferred from contract code/events. The day-born pool cohort and verifier sessions are experimental.",
        pair_source="https://github.com/Uniswap/v2-core/blob/master/contracts/UniswapV2Pair.sol",
        strict_excluded_queries=complete["queries"]-strict["queries"], strict=strict, event_order_sensitivity=complete),indent=2))
