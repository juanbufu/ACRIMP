"""Frozen three-way ENS replay. One arm per sequential call/process (codec scopes are global)."""
from collections import Counter
from contextlib import ExitStack
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import (
    adaptive_fused, compact_audit, ens_bench_kernel as ens, fresh_miller, hybrid_engine,
    hybrid_farcaster4k, miller_six, page4k_index as index, paper_pickle_bench,
)
from .local import exchange

ARMS = ("auto", "A", "B", "C", "A+C", "B+C", "PICKLE", "Miller", "compact-cold")
ROUTED = {"auto": "auto", "C": "A", "A+C": "A", "B+C": "B"}
COUNTS = ("a_n", "b_n", "full_n", "enter_n", "snapshot_n", "delta_n", "unchanged_n",
          "exit_n", "control_B", "local_skip_n", "trial_gain_B")


def run(arm, mapping, events):
    """Replay (row or None, caller, ordered writes) tuples, applying writes after each read.

    Reports process CPU nanoseconds including setup, index construction, both publisher
    candidates, verification, and update maintenance. Batches verify all answers at the
    authenticated position; one batch is one query.
    """
    if arm not in ARMS:
        raise ValueError(arm)
    if arm == "PICKLE":
        result = ens.run("pickle-demand", mapping, events)
        result.update(arm=arm, verified_queries=result["queries"], a_n=0, b_n=0, c_n=0)
        for field in COUNTS:
            result.setdefault(field, 0)
        return result

    with ExitStack() as stack:
        stack.enter_context(ens.ens_codec("proofcache"))
        if arm in ROUTED:
            dispatch = SimpleNamespace(execute=partial(exchange, ROUTED[arm]))
            stack.enter_context(patch.object(hybrid_engine, "adaptive_fused", dispatch))
        if arm == "Miller":
            stack.enter_context(patch.object(adaptive_fused, "consume", miller_six.consume_checkpoint))
        start = r.NOW()
        state = index.Index(mapping)
        initial_root = state.root.hex()
        build_ns = r.NOW() - start
        start = r.NOW()
        sessions = {}
        book = hybrid_engine.PriceBook(mapping, False) if arm in ROUTED else None
        view = hybrid_farcaster4k.EditView(state) if book else None
        setup_ns = r.NOW() - start
        requests = replies = update_ns = query_ns = updates = queries = peak = first_entry = 0
        stats = Counter(dict.fromkeys(COUNTS, 0))
        for row, who, writes in events:
            if row is not None:
                if who not in sessions:
                    start = r.NOW()
                    if arm in ROUTED:
                        sessions[who] = hybrid_engine.Session("capacity" if arm == "C" else "rent")
                    elif arm == "Miller":
                        sessions[who] = fresh_miller.setup(fresh_miller.MILLER)
                    elif arm == "compact-cold":
                        sessions[who] = None
                    else:
                        sessions[who] = paper_pickle_bench.clients("compact-deep", None)
                    setup_ns += r.NOW() - start
                start = r.NOW()
                if arm in ROUTED:
                    rec = sessions[who].query(row, state, book, r.DOMAIN)
                    resident = rec["peak_B"]
                elif arm == "compact-cold":
                    rec, resident = compact_audit.exchange("batch", None, row, state)
                else:
                    client, sender = sessions[who]
                    state.sender, sender.state = sender, state
                    client.memo.begin(row.q)
                    if arm == "Miller":
                        rec = adaptive_fused.execute(row, client, sender, state, {})
                        resident = fresh_miller.persistent(client)
                    else:
                        rec = exchange(arm, row, client, sender, state, {})
                        resident = client.peak
                query_ns += r.NOW() - start
                queries += 1
                requests += rec["request_B"]
                replies += rec["reply_B"]
                peak = max(resident, peak)
                if not first_entry and rec.get("enter_n"):
                    first_entry = queries
                stats.update({k: rec.get(k, 0) for k in COUNTS})
            if writes:
                start = r.NOW()
                if book:
                    book.observe(writes, view)
                state.update(writes)
                updates += len(writes)
                update_ns += r.NOW() - start
        if peak > r.LIMIT or state.max_used > index.PAGE_BYTES:
            raise ValueError("cache or page capacity exceeded")
        return dict(arm=arm, sessions=len(sessions), queries=queries, verified_queries=queries,
                    updates=updates, initial_root=initial_root, final_root=state.root.hex(),
                    request_B=requests, reply_B=replies, bytes=requests+replies, peak_B=peak,
                    c_n=stats["full_n"], first_snapshot_query=first_entry, **stats,
                    max_used_page_B=state.max_used, build_ns=build_ns, setup_ns=setup_ns,
                    update_ns=update_ns, query_ns=query_ns,
                    total_ns=build_ns+setup_ns+update_ns+query_ns)
