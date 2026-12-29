"""Single-process verified ENS replay using the frozen paper protocols and 4 KiB pages."""
from collections import defaultdict
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

from screening.daily_binding import auth, replay as r
from . import (adaptive_fused, compact_audit, compact_router, hybrid_engine, hybrid_farcaster4k,
               page4k_index as index, paper_pickle_bench, pickle_port)

ARMS = ("proofcache", "compact-router", "leaf-router", "pickle-demand", "snapshot")
DOMAIN = b"proofcache-ens-observed-directory-v1-chain-1"
KEY_BYTES, VALUE_BYTES = 52, 20


def slot(key):
    # Route by the name hash. The last 20 bytes are one of two resolver addresses.
    return int.from_bytes(key[30:32], "big") & 1023


def table_commitment(rows):
    """Rebuild the publisher's page/shard root independently from a decoded snapshot."""
    groups = defaultdict(list)
    for key, value in rows.items():
        groups[index.page_id(key)].append((key, value))
    empty = [auth._commit(prefix, 0, auth.ZERO) for prefix in range(256)]
    page_roots = [empty[i >> 4] for i in range(index.PAGE_COUNT)]
    for i, records in groups.items():
        leaves = [auth._leaf(k, v) for k, v in sorted(records)]
        page_roots[i] = auth._commit(i >> 4, len(records), auth._levels(leaves)[-1][0])
    return auth._levels(page_roots)[-1][0]


def ens_codec(arm):
    if arm not in ARMS:
        raise ValueError(arm)
    scope = ExitStack()
    scope.enter_context(index.codec())
    for owner, name, field in (
            (auth, "KEY_BYTES", KEY_BYTES), (auth, "VALUE_BYTES", VALUE_BYTES),
            (r, "key_slot", slot), (r, "DOMAIN", DOMAIN),
            (hybrid_engine, "UINT_RECORD", KEY_BYTES + VALUE_BYTES),
            (hybrid_engine, "table_root", table_commitment)):
        scope.enter_context(patch.object(owner, name, field))
    if arm == "compact-router":
        factory = SimpleNamespace(clients=lambda *_: compact_audit.setup("batch-cache"))
        scope.enter_context(patch.object(hybrid_engine, "paper_pickle_bench", factory))
        scope.enter_context(patch.object(hybrid_engine, "adaptive_fused",
                                         SimpleNamespace(execute=compact_router.compact_local)))
    if arm == "leaf-router":
        factory = SimpleNamespace(clients=lambda *_: paper_pickle_bench.clients("compact-leaf", None))
        scope.enter_context(patch.object(hybrid_engine, "paper_pickle_bench", factory))
    return scope


def run(arm, mapping, events):
    """Each event is (Row|None, caller, writes). Execute a row before its paired writes."""
    with ens_codec(arm):
        start = r.NOW()
        state = index.Index(mapping)
        initial_root = state.root.hex()
        build_ns = r.NOW() - start
        start = r.NOW()
        sessions = {}
        publisher = pickle_port.Publisher() if arm == "pickle-demand" else None
        book = None if publisher else hybrid_engine.PriceBook(mapping, False)
        view = hybrid_farcaster4k.EditView(state)
        setup_ns = r.NOW() - start
        update_ns = query_ns = requests = replies = peak = queries = updates = 0
        enter = full = snapshots = deltas = unchanged = first_snapshot_query = 0
        for row, who, writes in events:
            if row is not None:
                if who not in sessions:
                    start = r.NOW()
                    if publisher is not None:
                        sessions[who] = paper_pickle_bench.clients(arm, publisher)
                    else:
                        policy = "capacity" if arm == "snapshot" else "rent"
                        sessions[who] = hybrid_engine.Session(policy, r.LIMIT)
                    setup_ns += r.NOW() - start
                start = r.NOW()
                if publisher is not None:
                    client, sender = sessions[who]
                    state.sender, sender.state = sender, state
                    client.memo.begin(row.q)
                    publisher.subscribe(who, tuple(r.group(row.q)), state)
                    record = adaptive_fused.execute(row, client, sender, state, {})
                    resident = client.peak
                else:
                    record = sessions[who].query(row, state, book, DOMAIN)
                    resident = record["peak_B"]
                query_ns += r.NOW() - start
                queries += 1
                requests += record["request_B"]
                replies += record["reply_B"]
                peak = max(peak, resident)
                enter += record.get("enter_n", 0)
                full += record.get("full_n", 0)
                snapshots += record.get("snapshot_n", 0)
                deltas += record.get("delta_n", 0)
                unchanged += record.get("unchanged_n", 0)
                if not first_snapshot_query and record.get("enter_n", 0):
                    first_snapshot_query = queries
            if writes:
                start = r.NOW()
                if book is not None:
                    book.observe(writes, view)
                state.update(writes)
                if publisher is not None:
                    publisher.update(state, writes)
                update_ns += r.NOW() - start
                updates += len(writes)
        if peak > r.LIMIT or state.max_used > index.PAGE_BYTES:
            raise ValueError("cache or page capacity exceeded")
        return dict(arm=arm, queries=queries, updates=updates, sessions=len(sessions),
                    initial_root=initial_root, final_root=state.root.hex(), request_B=requests,
                    reply_B=replies, bytes=requests+replies, peak_B=peak,
                    enter_n=enter, full_n=full, snapshot_n=snapshots, delta_n=deltas,
                    unchanged_n=unchanged, first_snapshot_query=first_snapshot_query,
                    max_used_page_B=state.max_used, build_ns=build_ns, setup_ns=setup_ns,
                    update_ns=update_ns, query_ns=query_ns,
                    total_ns=build_ns + setup_ns + update_ns + query_ns)
