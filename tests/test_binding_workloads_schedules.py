import unittest

from screening.binding_workloads.schedules import (
    MATRIX_NAMES, make_matched_schedule, make_read_rich_schedule, make_schedule, phase_name,
)
from screening.daily_binding.replay import DATA, inputs


class WorkloadConstruction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not all((DATA / name).is_file() for name in ("initial.json.gz", "trace.jsonl.gz")):
            raise unittest.SkipTest("Farcaster daily trace inputs are required for the schedule integration tests")
        cls.initial, cls.rows = inputs()
        cls.updates = [r for r in cls.rows if r.writes]

    def test_truth_and_version_across_thinned_schedule(self):
        schedule = make_schedule(self.initial, self.rows, "mixed16", 41, cadence=8)
        state = self.initial.copy()
        self.assertEqual(len(schedule), len(self.updates))
        for index, (actual, original) in enumerate(zip(schedule, self.updates), 1):
            self.assertEqual(actual.version(), original.version())
            self.assertEqual(actual.writes, original.writes)
            self.assertEqual(bool(actual.q), index % 8 == 0)
            self.assertEqual(actual.kind, "lookup")
            self.assertEqual(tuple(state.get(k, 0) for k in actual.q), actual.truth)
            for k, v in actual.writes:
                if v:
                    state[k] = v
                else:
                    del state[k]
        self.assertEqual(len(state), 194065)

    def test_extra_read_cadences_preserve_version_truth_and_updates(self):
        expected = [(r.version(), r.writes) for r in self.updates]
        matched = make_matched_schedule(self.initial,self.rows,"mixed16",41)
        self.assertEqual([r.version() for r in matched], [r.version() for r in self.rows])
        rich = make_read_rich_schedule(self.initial,self.rows,"mixed16",41)
        self.assertEqual(len(rich), len(self.updates)*8)
        for n, r in enumerate(rich):
            self.assertEqual(r.version(),self.updates[n//8].version())
            self.assertEqual(bool(r.writes), n%8 == 7)
        for records in (rich, matched):
            self.assertEqual(expected, [(r.version(),r.writes) for r in records if r.writes])
            state = self.initial.copy()
            for r in records:
                self.assertEqual(r.truth,tuple(state.get(k,0) for k in r.q))
                for k,v in r.writes:
                    if v:
                        state[k]=v
                    else:
                        del state[k]
        # At k=1 the extra API exactly reproduces the main design.
        self.assertEqual(make_read_rich_schedule(self.initial,self.rows,"mixed16",41,1),
                         make_schedule(self.initial,self.rows,"mixed16",41))

    def test_no_query_lookahead_and_distinct_hot_sets(self):
        full = make_schedule(self.initial, self.rows, "mixed16", 73)
        self.assertEqual(full[:35], make_schedule(self.initial,self.updates[:35],"mixed16",73))
        pools = {"dense":set(), "rotated":set(), "wide":set()}
        for i, r in enumerate(full):
            mode = phase_name("mixed16",73,i)
            self.assertEqual(len(set(r.q)), len(r.q))
            self.assertEqual(len(r.q), 1 if mode == "sparse" else 32)
            if mode in pools:
                pools[mode].update(k[0] for k in r.q)
        self.assertEqual(len(pools["dense"]), 8)
        self.assertEqual(len(pools["rotated"]), 8)
        self.assertFalse(pools["dense"] & pools["rotated"])
        self.assertGreater(len(pools["wide"]), 200)

    def test_matrix_shape_and_temporal_reuse(self):
        self.assertEqual(len(MATRIX_NAMES), 24)
        for name in MATRIX_NAMES:
            rows = make_schedule(self.initial,self.updates[:10],name,101)
            for row in rows:
                self.assertEqual(len(row.q), int(name.split('-')[0][1:]))
                self.assertEqual(len(row.q),len(set(row.q)))
                if '-s1-' in name:
                    self.assertEqual(len({k[0] for k in row.q}), 1)
                if '-s8-' in name:
                    self.assertEqual(len({k[0] for k in row.q}),min(8,len(row.q)))
        counts=[]
        for name in ("q32-s1-r0", "q32-s1-r75"):
            rows=make_schedule(self.initial,self.updates[:32],name,41)
            counts.append(sum(len(set(a.q) & set(b.q)) for a,b in zip(rows,rows[8:])))
        self.assertGreater(counts[1], counts[0]+300)


if __name__ == "__main__":
    unittest.main()
