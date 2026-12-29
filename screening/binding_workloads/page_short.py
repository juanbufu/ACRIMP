"""Five interleaved timing repeats with identical compact request encoding."""

from unittest.mock import patch
from functools import partial
from . import bench, full90, omit, page_session, short_full
from screening.daily_binding import replay


def main():
    base, original = replay.inputs()
    out = []
    configs = {
        "compact-push": (("incremental", 1), page_session.push),
        "compact-pull": (("incremental", 1), page_session.pull),
        "omit-page": (("incremental", 1), partial(omit.execute, reuse=False)),
    }
    with patch.dict(short_full.CONFIGS, configs, clear=True):
        for seed in (100003, 100019, 100043):
            rows = short_full.schedules.make_schedule(base, original, "q32-s8-r75", seed, 8)
            for rep in range(5):
                for result in short_full.measure(base, rows, rep):
                    result.update(seed=seed)
                    out.append(result)
    bench.write_csv(full90.OUT / "page-short.csv", out)


if __name__ == "__main__":
    main()
