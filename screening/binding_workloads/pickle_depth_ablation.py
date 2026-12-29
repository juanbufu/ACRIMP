"""Post hoc: compare missing depth caps with the frozen deepest-feasible rule."""

import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import bench
from . import paper_pickle_bench as replay

ARMS = (
    "compact-deep",
    "compact-depth3",
    "compact-depth5",
    "compact-depth6",
    "compact-depth7",
    "pickle-demand",
    "compact-frontier",
)


def run(window):
    with TemporaryDirectory() as temp:
        out = Path(temp)
        with patch.object(replay, "OUT", out), patch.object(replay, "ARMS", ARMS):
            replay.run(window, 0)
        with (out / f"{window}-0.csv").open() as f:
            records = {r["arm"]: r for r in csv.DictReader(f)}
    fields = (
        "bytes",
        "request_B",
        "reply_B",
        "input_sha256",
        "initial_root",
        "final_root",
    )
    assert all(
        records["compact-deep"][k] == records["compact-depth7"][k] for k in fields
    )
    for path in sorted(replay.OUT.glob(f"{window}-[0-9].csv")):
        with path.open() as f:
            for previous in csv.DictReader(f):
                arm = previous["arm"]
                if arm in records:
                    assert all(records[arm][k] == previous[k] for k in fields)
    bench.write_csv(replay.OUT / f"posthoc-depth-{window}.csv", list(records.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("window", choices=["original90d", "new72h"])
    run(parser.parse_args().window)
