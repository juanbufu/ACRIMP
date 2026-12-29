"""One preregistered bandwidth-only sweep on the fresh 72h trace, using the main runner."""

import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import bench
from . import paper_pickle_bench as replay

SIMPLE = (
    "compact-frontier",
    "compact-depth1",
    "compact-depth2",
    "compact-depth4",
    "compact-leaf",
    "compact-whole",
    "compact-after-2",
    "compact-after-8",
    "compact-after-32",
    "compact-min",
    "journal-frontier-1",
    "journal-frontier-4",
    "journal-frontier-255",
    "journal-frontier-choose",
)
GRID = ("compact-deep", "pickle-demand", *SIMPLE)


def main():
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        with patch.object(replay, "OUT", folder), patch.object(replay, "ARMS", GRID):
            replay.run("new72h", 0)
        with (folder / "new72h-0.csv").open() as f:
            rows = list(csv.DictReader(f))
    by_arm = {r["arm"]: r for r in rows}
    assert len(by_arm) == len(GRID)
    assert all(
        int(r["calls"]) == 60634
        and int(r["keys"]) == 60865
        and int(r["edit_groups"]) == 14246
        and int(r["sessions"]) == 25
        for r in rows
    )
    assert len({r["input_sha256"] for r in rows}) == 1
    for name in (
        "input_sha256",
        "initial_root",
        "final_root",
        "request_B",
        "reply_B",
        "bytes",
    ):
        for peer in sorted(replay.OUT.glob("new72h-[0-9].csv")):
            with peer.open() as f:
                for old in csv.DictReader(f):
                    if old["arm"] in by_arm:
                        assert old[name] == by_arm[old["arm"]][name], (old["arm"], name)
    bench.write_csv(
        replay.OUT / "simple-grid-holdout.csv",
        sorted(rows, key=lambda r: int(r["bytes"])),
    )


if __name__ == "__main__":
    main()
