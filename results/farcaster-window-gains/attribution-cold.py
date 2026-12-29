"""Replay whole-window joint suppressions plus independent cold checks of four source forks."""
import csv
import runpy
from pathlib import Path

import attribution
from screening.binding_workloads import fresh72_replay as fresh, page4k_index, paper_pickle_bench

HERE = Path(__file__).resolve().parent
charge = runpy.run_path(str(HERE / 'attribution-fork.py'))['charge']


def main():
    with (HERE / 'attribution-forks.csv').open() as f:
        forks = {int(r['send']): r for r in csv.DictReader(f)}
    paid = set(forks)
    direct = {q for q in paid if int(forks[q]['used_nodes'])}
    scenarios = {'actual': set(), 'all-paid': paid, 'paid-direct': direct, 'paid-no-direct': paid - direct}
    for q in (652, 1449, 3630, 9357):
        scenarios[str(q)] = {q}
    sessions = {key: {} for key in scenarios}
    totals = {key: 0 for key in scenarios}
    observed = {int(r['seq']): int(r['deep_B']) for r in attribution.read('reuse-queries.csv.gz')}
    mapping, events = fresh.load_trace(fresh.INPUT)
    state = page4k_index.Index(mapping)
    seq = 0
    with page4k_index.codec():
        for row, who, edits in events:
            if edits:
                state.update(edits)
                continue
            seq += 1
            for key, suppress in scenarios.items():
                if who not in sessions[key]:
                    sessions[key][who] = paper_pickle_bench.clients('compact-deep', None)
                pair = sessions[key][who]
                pair[1].mode = 'leaf' if seq in suppress else 'deep'
                wire = charge(row, state, pair)
                totals[key] += wire
                if key == 'actual':
                    assert wire == observed[seq]
    assert seq == len(observed) == 36531
    rows = []
    for key, suppress in scenarios.items():
        diff = totals[key] - totals['actual']
        if key.isdecimal():
            assert diff == int(forks[int(key)]['suppressed_minus_actual_whole_B'])
        rows.append(dict(scenario=key, suppressed_queries=len(suppress), verified_queries=seq,
                         wire_B=totals[key], suppressed_minus_actual_whole_B=diff))
    attribution.write('cold', rows)
    print(rows)


if __name__ == '__main__':
    main()
