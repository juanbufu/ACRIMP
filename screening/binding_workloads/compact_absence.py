"""Bytes saved by sharing opened predecessor/successor paths *within one absent key*."""
from collections import Counter
from screening.daily_binding import auth
from . import bench, fresh72_replay as fresh, native_jmt_proofcache as archived, page4k_index as ix

OUT = fresh.OUT.parent / 'compact-audit'


def measure(label, initial, events):
    state = ix.Index(initial)
    c = Counter()
    for row, edits in events:
        if row and row.q:
            c['queries'] += 1
            for key, truth in zip(row.q, row.truth):
                c['keys'] += 1
                page = state.pages[ix.page_id(key)]
                assert truth == page.mapping.get(key, 0)
                ids = auth._which([key], page.keys)
                if len(ids) != 2:
                    continue
                assert not truth and ids[1] == ids[0] + 1
                c['two_boundary_absences'] += 1
                for name, group in [('joint', ids), ('separate', ids[:1]), ('separate', ids[1:])]:
                    n = len(page.keys)
                    buf = auth._frontier(page.levels, group, n)
                    r = auth._Reader(buf)
                    leaves = {i: auth._leaf(page.keys[i], page.mapping[page.keys[i]]) for i in group}
                    assert auth._recover(leaves, n, r) == page.levels[-1][0]
                    r.done()
                    c[name] += len(buf)
        for write in edits:
            state.update(write)
    return dict(workload=label, queries=c['queries'], keys=c['keys'],
                two_boundary_absences=c['two_boundary_absences'], separate_digest_B=c['separate'],
                joint_digest_B=c['joint'], saved_B=c['separate']-c['joint'], final_root=state.root.hex())


def main():
    init, ev = fresh.load_trace(fresh.INPUT)
    rows = [measure('fresh-farcaster', init, ((r,[w] if w else []) for r,_,w in ev))]
    for name in ('farcaster', 'caller'):
        init, ev = archived.inputs(name)
        rows.append(measure(name,init,((r,e) for r,_,e in ev)))
    OUT.mkdir(exist_ok=True)
    bench.write_csv(OUT/'within-key-absence.csv', rows)
    for row in rows:
        print(row)


if __name__ == '__main__':
    main()
