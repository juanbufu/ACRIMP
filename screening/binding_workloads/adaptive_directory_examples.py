"""Count repair depths on the real 72-hour stream, outside the timed comparison."""

from collections import Counter

from screening.daily_binding import replay as r

from . import adaptive_directory as directory
from . import adaptive_directory_bench as run
from . import adaptive_fused as fused
from . import bench, policies


def main():
    initial, rows = r.inputs()
    state = run.ServingState(initial)
    histogram = Counter()
    examples = {}

    class Observed(directory.Memo):
        def repair_node(self, state, node):
            chosen = super().repair_node(state, node)
            levels = chosen.bit_length() - node.bit_length()
            histogram[levels] += 1
            examples.setdefault(levels, (row.b, row.txi, row.i, node, chosen))
            return chosen

    c = policies.make_client("points", 65535)
    m = Observed("compact-deep")
    c.memo = directory.Memo("compact-deep")
    m.state = state
    calls = 0
    for row in rows:
        c.memo.begin(row.q)
        fused.execute(row, c, m, state, {})
        if row.writes:
            state.update(row.writes)
        calls += 1
    assert calls == 2012 and len(histogram) > 2
    out = []
    for levels, n in sorted(histogram.items()):
        b, tx, i, frontier, chosen = examples[levels]
        out.append(
            {
                "levels": levels,
                "occurrences": n,
                "first_block": b,
                "tx_index": tx,
                "call_index": i,
                "frontier_node": frontier,
                "repair_node": chosen,
            }
        )
    bench.write_csv(run.OUT / "72h-depths.csv", out)


if __name__ == "__main__":
    main()
