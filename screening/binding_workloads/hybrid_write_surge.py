"""Controlled post-purchase test: identical USDC prefix, reads and cache, varied updates."""
from collections import Counter
from dataclasses import replace
from statistics import median
from unittest.mock import patch

from screening.daily_binding import replay as r
from . import bench, hybrid_engine, hybrid_farcaster4k as common
from . import independent_replay as source, page4k_index as ix, roster_confirmation
from . import smallpage_usdc as usdc

OUT = r.ROOT / 'results/hybrid-write-surge'
ARMS = ('rent', 'count', 'capacity', usdc.WHOLE, 'compact-deep', 'compact-leaf')


def run(initial, events, busy, rep):
    truth = initial.copy()
    state = ix.Index(initial)
    view = common.EditView(state)
    book = hybrid_engine.PriceBook(initial, True)
    sessions = {arm: [usdc.CachedFullClient(), None] if arm == usdc.WHOLE
                else common.setup(arm, None) for arm in ARMS}
    stats = {(p, a): Counter() for p in ('prefix', 'suffix') for a in ARMS}
    rows = []

    def update(edits, phase):
        t = r.NOW()
        book.observe(edits, view)
        journal_time = r.NOW() - t
        t = r.NOW()
        state.update(edits)
        index_time = r.NOW() - t
        for a in ARMS:
            stats[phase, a]['write_ns'] += index_time + (
                journal_time if a in (*common.SELECTORS, usdc.WHOLE) else 0)
        for k, v in edits:
            if v:
                truth[k] = v
            else:
                truth.pop(k, None)

    def read(row, phase, seq):
        assert row.truth == tuple(truth.get(k, 0) for k in row.q)
        entered = False
        for arm in r.round_robin(ARMS, seq + rep):
            t = r.NOW()
            rec, peak = usdc.one(arm, sessions[arm], 'shared', row, state, book, None)
            cost = r.NOW() - t
            assert peak <= r.LIMIT
            n = rec['request_B'] + rec['reply_B']
            stats[phase, arm].update(wire_B=n, query_ns=cost, full=int(rec.get('full_n', 0)), queries=1)
            rows.append(dict(case=busy, phase=phase, seq=seq, arm=arm, root=state.root.hex(), wire_B=n))
            if arm == 'rent':
                entered = bool(rec.get('enter_n'))
        return entered

    it = iter(events)
    prefix_n = 0
    for row, _, _, changes in it:
        if changes:
            update(changes, 'prefix')
        if row.q:
            prefix_n += 1
            if read(row, 'prefix', prefix_n):
                break
    assert prefix_n == 17
    keys = sorted(truth)[::max(1,len(truth)//32)][:32]
    assert len(keys) == 32
    suffix_n = 0
    for row, _, _, _ in it:
        if not row.q:
            continue
        if busy and suffix_n:
            update([(k, 1-truth.get(k,0)) for k in keys], 'suffix')
        suffix_n += 1
        read(replace(row, truth=tuple(truth.get(k,0) for k in row.q)), 'suffix', suffix_n)
        if suffix_n == 64:
            break
    assert suffix_n == 64 and state.root == usdc.roster_root(sorted(truth))
    return [dict(busy=busy, rep=rep, phase=p, arm=a, **s) for (p,a),s in stats.items()], rows


def main():
    initial, events, _ = source.read_inputs()
    OUT.mkdir(exist_ok=True)
    runs, trace = [], []
    with ix.codec(), patch.object(r, 'DOMAIN', source.DOMAIN), patch.object(
            roster_confirmation, 'Client', usdc.CachedFullClient):
        first = {}
        for rep in range(3):
            for busy in (False, True):
                met, rows = run(initial, events, busy, rep)
                sig = {(v['phase'],v['seq'],v['arm']):(v['root'],v['wire_B']) for v in rows}
                if rep == 0:
                    first[busy] = sig
                    trace.extend(rows)
                assert sig == first[busy]
                runs.extend(met)
        assert all(first[1][k] == v for k,v in first[0].items() if k[0] == 'prefix')
    bench.write_csv(OUT/'queries.csv', trace)
    bench.write_csv(OUT/'repeats.csv', runs)
    for busy in (False, True):
        for arm in ARMS:
            rr = [s for s in runs if s['busy']==busy and s['arm']==arm and s['phase']=='suffix']
            print(busy, arm, rr[0]['wire_B'], round(median(s['query_ns']+s.get('write_ns',0) for s in rr)/1e6,2))


if __name__ == '__main__':
    main()
