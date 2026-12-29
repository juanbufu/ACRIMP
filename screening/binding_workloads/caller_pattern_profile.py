"""Join frozen per-query bytes and direct reuse to real registry calls of one validator."""
import argparse
import csv
import gzip
import json
import struct
from collections import Counter, defaultdict
from pathlib import Path

TARGET = '00000000fc700472606ed4fa22623acf62c60553'


def read_csv(path):
    opener = gzip.open if path.suffix == '.gz' else open
    with opener(path, 'rt', newline='') as f:
        yield from csv.DictReader(f)


def validator_calls(decoded):
    calls = {}
    seq = 0
    previous = b''
    for path in sorted(decoded.glob('*-reads.jsonl.gz')):
        with gzip.open(path, 'rt') as file:
            for line in file:
                row = json.loads(line)
                seq += 1
                position = struct.pack('>III', row['b'], row['txi'], row['i'])
                assert position > previous
                previous = position
                if row['caller'].lower().removeprefix('0x') == TARGET:
                    assert len(row['q']) == 1, (seq, row['q'])
                    calls[seq] = (row, position.hex())
    assert calls
    return calls


def profile(decoded, query_path, node_path):
    calls = validator_calls(decoded)
    wires = {}
    for row in read_csv(query_path):
        seq = int(row['seq'])
        if seq in calls:
            assert row['position'] == calls[seq][1] and seq not in wires
            wires[seq] = (int(row['deep_B']), int(row['leaf_B']),
                          int(row['pickle_B']) if 'pickle_B' in row else None)
    assert wires.keys() == calls.keys()
    strata = defaultdict(Counter)
    addresses = defaultdict(Counter)
    previous_idof_key = None
    previous_call = None
    for seq, (row, _) in calls.items():
        key, kind = row['q'][0], row['kind']
        prev_key = 'initial' if previous_idof_key is None else 'same' if key == previous_idof_key else 'different'
        deep, leaf, pickle_bytes = wires[seq]
        net = leaf - deep
        same_request_second = bool(previous_call and kind == 'verifyFidSignature'
                                   and previous_call['kind'] == 'idOf' and row['tx'] == previous_call['tx']
                                   and row['path'][:-1] == previous_call['path'][:-1] and row['q'] == previous_call['q'])
        sample = Counter(queries=1, deep_B=deep, leaf_B=leaf, net_saved_B=net,
                         wins=int(net > 0), ties=int(net == 0), losses=int(net < 0),
                         immediate_second=int(same_request_second))
        if pickle_bytes is not None:
            sample.update(pickle_B=pickle_bytes, pickle_minus_deep_B=pickle_bytes - deep)
        strata[f'{kind}/{prev_key}'].update(sample)
        addresses[key].update(sample)
        if kind == 'idOf':
            previous_idof_key = key
        previous_call = row
    links = Counter()
    selections = Counter()
    for node in read_csv(node_path):
        if node['caller'].lower().removeprefix('0x') != TARGET:
            continue
        selected, reused = int(node['seq']), int(node['first_direct'])
        origin = calls[selected][0]
        selections['all'] += 1
        if reused:
            assert reused > selected
            result = calls[reused][0]
            same_tx = result['tx'] == origin['tx']
            same_key = result['q'] == origin['q']
            links[(origin['kind'], result['kind'], same_tx, same_key)] += 1
            selections['direct'] += 1
    return dict(caller='0x'+TARGET, target_queries=len(calls),
                distinct_transactions=len({row['tx'] for row, _ in calls.values()}),
                distinct_signers=len(addresses),
                strata=dict(strata), selections=dict(selections),
                direct_reuse=[dict(origin=o, later=r, same_tx=t, same_key=k, nodes=count)
                              for (o, r, t, k), count in sorted(links.items())],
                signers_by_reads=[dict(signer=k, **v) for k, v in
                                  sorted(addresses.items(), key=lambda item: -item[1]['queries'])])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('decoded', 'queries', 'nodes', 'out'):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    result = profile(args.decoded, args.queries, args.nodes)
    args.out.write_text(json.dumps(result, indent=2)+'\n')
