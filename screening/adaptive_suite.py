"""Train/freeze/holdout screening for authenticated repair policies.

Network values are explicit models, not measured HTTP/RPC performance. Record
subsets are disjoint; corruption and network environments are synthetic.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
import time

from screening.repair import run_case as fixed_case

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'results/adaptive-repair'
METHODS = (['full'] + [kind + ':' + str(width) for kind in ('fixed', 'lazyfixed')
                         for width in (1, 4, 16, 64, 256, 1024, 4096)] +
           ['jump' + str(fanout) + ':' + str(width) for fanout in (4, 16, 64) for width in (4, 16, 64)])
MODES = ['clean', 'sparse1', 'sparse8', 'burst8', 'rate001', 'dense25']
NETWORKS = [('1Mbps-10ms', 125000, 10), ('10Mbps-30ms', 1250000, 30), ('100Mbps-50ms', 12500000, 50)]
PRIOR = .001  # Fixed before training; not the injected fault fraction of a test case.


def corrupt(records, mode, seed):
    n = len(records)
    counts = {'clean': 0, 'sparse1': 1, 'sparse8': 8, 'burst8': 8,
              'rate001': max(1, math.ceil(n * .001)), 'dense25': n // 4}
    if mode not in counts or n < 8:
        raise ValueError('unsupported fault case')
    count = counts[mode]
    rng = random.Random(f'{seed}:{n}:{mode}')
    start = rng.randrange(n - count + 1)
    positions = list(range(start, start + count)) if mode == 'burst8' else rng.sample(range(n), count)
    result = list(records)
    for index in positions:
        record = result[index]
        middle = len(record) // 2
        result[index] = record[:middle] + bytes([record[middle] ^ 1]) + record[middle+1:]
    return result, count


def latency(row, bandwidth, rtt):
    return float(row['cpu_ms']) + 1000 * int(row['total_bytes']) / bandwidth + int(row['rounds']) * rtt


def pick_fixed(train, network):
    _, bandwidth, rtt = network
    scores = {m: statistics.mean(latency(r, bandwidth, rtt) for r in train if r['method'] == m)
              for m in METHODS}
    return min(scores, key=lambda m: (scores[m], METHODS.index(m))), scores


def summarize(raw):
    result = dict(raw)
    result.pop('decision_log', None)
    return {k: v for k, v in result.items() if isinstance(v, (str, int, float, bool)) or v is None}


def save_csv(path, rows):
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def source_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_data():
    path = ROOT / 'data/raw/hop-finalDistribution.csv'
    manifest = json.loads((ROOT / 'data/manifest.json').read_text())
    if source_hash(path) != manifest['sha256']:
        raise ValueError('data source changed')
    with path.open() as f:
        reader = csv.DictReader(f)
        fields = reader.fieldnames
        rows = [json.dumps([row[k] for k in fields], separators=(',', ':')).encode() for row in reader]
    order = list(range(len(rows)))
    random.Random(20261106).shuffle(order)
    cuts = [('train4096', 0, 4096), ('test4096', 4096, 8192), ('test16384', 8192, 24576),
            ('large65536', 24576, 90112)]
    splits = {name: [rows[i] for i in order[start:end]] for name, start, end in cuts}
    info = {'source_rows': len(rows), 'input_sha256': manifest['sha256'], 'split_seed': 20261106,
            'splits': {name: {'start': start, 'end_exclusive': end, 'n': end-start,
                             'indices_sha256': hashlib.sha256(json.dumps(order[start:end]).encode()).hexdigest()}
                       for name, start, end in cuts},
            'unused_for_bounded_run': len(rows)-90112}
    return splits, info


def invoke(records, damaged, method, network=None):
    if method == 'adaptive':
        from screening.adaptive_repair import run_case
        _, bandwidth, rtt = network
        return run_case(records, damaged, codec='zstd', rtt_ms=rtt,
                        bandwidth_bytes_s=bandwidth, prior_fault_rate=PRIOR)
    return fixed_case(records, damaged, method, codec='zstd')


def run(large=False):
    OUT.mkdir(parents=True, exist_ok=True)
    splits, split_info = load_data()
    freeze_file = OUT / 'frozen-config.json'
    engine_path = ROOT / 'screening/adaptive_repair.py'
    if not engine_path.exists():
        raise RuntimeError('adaptive engine not yet available')
    if not large:
        training = []
        for seed in (17, 29):
            for mode in MODES:
                damaged, count = corrupt(splits['train4096'], mode, seed)
                for method in METHODS:
                    row = summarize(invoke(splits['train4096'], damaged, method))
                    row.update(split='train4096', seed=seed, mode=mode, injected_faults=count)
                    training.append(row)
        save_csv(OUT / 'train.csv', training)
        fixed = {net[0]: dict(zip(('method', 'all_scores_ms'), pick_fixed(training, net))) for net in NETWORKS}
        config = {'created_unix': time.time(), 'adaptive_prior': PRIOR, 'fixed_by_network': fixed,
                  'family_winners': {net[0]: {family: min((m for m in METHODS if (m == 'full' if family == 'full' else m.startswith(family))),
                            key=lambda m: fixed[net[0]]['all_scores_ms'][m]) for family in ('full', 'fixed', 'lazyfixed', 'jump')} for net in NETWORKS},
                  'selection': 'Minimum mean modeled query latency over equal-weight 6 fault modes x 2 training seeds; same objective for every fixed candidate',
                  'train_seeds': [17,29], 'test_seeds': [43,71], 'networks': NETWORKS,
                  'methods': METHODS, 'modes': MODES, 'data': split_info,
                  'engine_sha256': source_hash(engine_path), 'suite_sha256': source_hash(Path(__file__)),
                  'timing': 'Sequential, 3 repeat medians on heldout candidate and train-selected baseline; no live network',
                  'limitations': 'Synthetic fault distribution; honest available recovery replica; publisher root is trusted out-of-band; no query completeness or identity truth claim'}
        freeze_file.write_text(json.dumps(config, indent=2)+'\n')
        print('FROZEN ' + json.dumps({k:v['method'] for k,v in fixed.items()}), flush=True)
    else:
        config = json.loads(freeze_file.read_text())
        if config['engine_sha256'] != source_hash(engine_path) or config['suite_sha256'] != source_hash(Path(__file__)):
            raise ValueError('frozen code changed; do not silently reuse holdout')
    test_names = ['large65536'] if large else ['test4096', 'test16384']
    results, diagnostics, repeats = [], [], []
    for split in test_names:
        records = splits[split]
        for seed in (43, 71):
            for mode in MODES:
                damaged, count = corrupt(records, mode, seed)
                # All fixed policies get the same query; oracle is diagnostics only.
                baseline_rows = []
                order = list(METHODS)
                random.Random(f'{split}:{seed}:{mode}').shuffle(order)
                for method in order:
                    row = summarize(invoke(records, damaged, method))
                    row.update(split=split, seed=seed, mode=mode, injected_faults=count)
                    baseline_rows.append(row)
                    diagnostics.append(row)
                for network in NETWORKS:
                    name, bandwidth, rtt = network
                    selected = config['fixed_by_network'][name]['method']
                    # Selected baseline already has one measurement; repeat twice more.
                    fixed_samples = [r for r in baseline_rows if r['method'] == selected]
                    adaptive_samples = []
                    for repeat in range(3):
                        method_order = ['adaptive', selected] if repeat % 2 == 0 else [selected, 'adaptive']
                        for method in method_order:
                            if method == selected and repeat == 0:
                                continue
                            sample = summarize(invoke(records, damaged, method, network))
                            sample.update(split=split, seed=seed, mode=mode, network=name,
                                          selected_policy=method, repeat=repeat, injected_faults=count)
                            repeats.append(sample)
                            (adaptive_samples if method == 'adaptive' else fixed_samples).append(sample)
                    compact = []
                    for label, samples in [('train_selected',fixed_samples), ('adaptive',adaptive_samples)]:
                        row = dict(samples[0])
                        for metric in ('cpu_ms','construction_ms','encoding_ms','policy_ms'):
                            if all(metric in x for x in samples):
                                row[metric] = statistics.median(float(x[metric]) for x in samples)
                        for metric in ('total_bytes','rounds'):
                            if len({x[metric] for x in samples}) != 1:
                                raise AssertionError('nondeterministic protocol accounting')
                        row.update(split=split,seed=seed,mode=mode,network=name,label=label,
                                   injected_faults=count, baseline_method=selected,
                                   modeled_ms=latency(row,bandwidth,rtt), timing_repeats=3)
                        row['modeled_cold_ms'] = row['modeled_ms'] + float(row['construction_ms'])
                        row.pop('repeat',None)
                        compact.append(row)
                    oracle = min(baseline_rows, key=lambda x: latency(x,bandwidth,rtt))
                    for row in compact:
                        row['oracle_method_diagnostic'] = oracle['method']
                        row['oracle_modeled_ms_diagnostic'] = latency(oracle,bandwidth,rtt)
                        results.append(row)
                print(f'DONE {split} {seed} {mode}', flush=True)
        # Incrementally preserve evidence after each completed record split.
        prefix = 'large' if large else 'heldout'
        save_csv(OUT / (prefix+'.csv'), results)
        save_csv(OUT / (prefix+'-oracle-diagnostics.csv'), diagnostics)
        save_csv(OUT / (prefix+'-timing-repeats.csv'), repeats)
    print(json.dumps({'results':len(results),'diagnostic_cases':len(diagnostics),'out':str(OUT)}), flush=True)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--large', action='store_true')
    args=parser.parse_args()
    run(args.large)
