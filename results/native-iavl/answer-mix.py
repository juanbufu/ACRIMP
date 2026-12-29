"""Partition the two monthly byte totals by oracle answer, without restarting either cache."""
import csv
import gzip
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[1]


def main():
    groups = {}
    with (ROOT / 'work/cache-lifetime/inputs.tsv').open() as src, \
         gzip.open(OUT / 'iavl-queries.csv.gz', 'rt') as native, \
         gzip.open(ROOT / 'results/cache-lifetime/outputs/proofcache-1d-queries.csv.gz', 'rt') as crimp:
        reads = (line.rstrip().split('\t') for line in src if line.startswith('Q\t'))
        for n, (read, i, c) in enumerate(zip(reads, csv.DictReader(native), csv.DictReader(crimp), strict=True), 1):
            _, pos, caller, _, pairs = read
            assert i['position'] == pos and int(c['seq']) == n and c['caller'] == caller and int(c['block']) == int(pos[:8], 16)
            vals = [int(pair.split('=')[1]) for pair in pairs.split(',')]
            group = 'includes_absence' if 0 in vals else 'all_present'
            row = groups.setdefault(group, dict(queries=0, key_reads=0, absent_keys=0, crimp_B=0, iavl_B=0))
            row['queries'] += 1
            row['key_reads'] += len(vals)
            row['absent_keys'] += vals.count(0)
            for field, ledger in [('crimp_B', c), ('iavl_B', i)]:
                row[field] += int(ledger['request_B']) + int(ledger['reply_B'])
    expected = json.loads((OUT / 'summary.json').read_text())
    for k in ('queries', 'key_reads', 'crimp_B', 'iavl_B'):
        assert sum(row[k] for row in groups.values()) == expected[k]
    with (OUT / 'answer-mix.csv').open('w', newline='') as dest:
        w = csv.DictWriter(dest, ['answer_group', *next(iter(groups.values()))])
        w.writeheader()
        for group, row in sorted(groups.items()):
            w.writerow(dict(answer_group=group, **row))


if __name__ == '__main__':
    main()
