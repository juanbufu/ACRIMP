"""Frozen short-window query seeds; matched CPU with interleaved method order."""

from unittest.mock import patch

from screening.daily_binding import replay as r

from . import adaptive_admission as a
from . import adaptive_cohort as cohort
from . import adaptive_cost as cost
from . import bench, policies, schedules


def main():
    initial, original = r.inputs()
    configs = {
        s: a.CONFIGS[s]
        for s in (
            "group-h4",
            "group-h16",
            "group-missing",
            "rent50",
            "rent62",
            "d8a4",
            "q32",
        )
    }
    configs.update(
        {
            s: (s, 0)
            for s in (
                "cohort4",
                "cohort-unbounded",
                "cohort-hit",
                "cohort-count",
                "cost",
            )
        }
    )

    def factory(name, param):
        if name in cohort.MODES:
            return cohort.Cohort(name)
        if name in cost.MODES:
            return cost.Cost(name)
        return a.factory(name, param)

    def execute(row, client, memo, state, history):
        handler = cohort.execute if isinstance(client, cohort.Cohort) else a.execute
        return handler(row, client, memo, state, history)

    out = []
    for seed in (93281, 519473, 706233):
        with patch.object(schedules, "AddressSampler", a.Drift):
            rows = schedules.make_matched_schedule(initial, original, "q32-s8-r0", seed)
        assert [(x.version(), x.writes) for x in rows] == [
            (x.version(), x.writes) for x in original
        ]
        for rep in range(3):
            with (
                patch.object(policies, "make_client", factory),
                patch.object(r, "execute", execute),
            ):
                records, _, _ = bench.one(initial, rows, configs, rep=rep)
            out.extend([dict(seed=seed, **record) for record in records])
    bench.write_csv(a.OUT / "cohort-confirmation.csv", out)


if __name__ == "__main__":
    main()
