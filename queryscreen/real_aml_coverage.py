"""Certify minimum recipient cardinality across uncertain historical AML query heads.

Each bin shares [last_head-199, first_head]. Counting a subset of real recipients
within these blocks gives a valid lower bound for every head in the bin. Select
successive Parquet row groups until all complete bins for the date pass.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import tempfile
import time
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data/raw/real-access'
OUT = DATA / 'aml-coverage'
WORK = ROOT / 'work/aml-coverage'
BASE = 'https://aws-public-blockchain.s3.us-east-2.amazonaws.com/'
COINS = pa.array(['0xdac17f958d2ee523a2206206994597c13d831ec7',
                  '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48',
                  '0x6b175474e89094c44da98b954eedeac495271d0f'])
COLUMNS = ['token_address', 'to_address', 'block_number']
PADDED = re.compile(r'0x0{24}([a-f0-9]{40})')
LIMIT = 5120


def get(url, span=None):
    headers = {} if span is None else {'Range': f'bytes={span[0]}-{span[1]}'}
    for attempt in range(5):
        try:
            with urlopen(Request(url, headers=headers), timeout=45) as r:
                if span is not None:
                    assert r.status == 206 and r.headers['Content-Range'].split('/')[0] == headers['Range'].replace('=', ' ')
                data = r.read()
                assert span is None or len(data) == span[1] - span[0] + 1
                return data
        except (OSError, TimeoutError):
            if attempt == 4:
                raise
            time.sleep(1 + attempt)


def object_for(day):
    obj = ET.fromstring(get(BASE + '?list-type=2&prefix=v1.0/eth/token_transfers/date=' + day + '/'))
    items = [el for el in obj.findall('{*}Contents') if el.findtext('{*}Key').endswith('.parquet')]
    assert obj.findtext('{*}IsTruncated') == 'false' and len(items) == 1
    el = items[0]
    return BASE + quote(el.findtext('{*}Key'), safe='/='), int(el.findtext('{*}Size')), el.findtext('{*}ETag')


def metadata(fd, url, size):
    tail = get(url, (size - 8, size - 1))
    assert tail[4:] == b'PAR1'
    n = struct.unpack('<I', tail[:4])[0]
    footer = get(url, (size - 8 - n, size - 9)) + tail
    fd.truncate(size)
    os.pwrite(fd.fileno(), b'PAR1', 0)
    os.pwrite(fd.fileno(), footer, size - len(footer))
    return pq.ParquetFile(fd), len(footer)


def chunks(p, i):
    group = p.metadata.row_group(i)
    for col in COLUMNS:
        meta = group.column(p.schema.names.index(col))
        start = meta.dictionary_page_offset if meta.has_dictionary_page else meta.data_page_offset
        end = start + meta.total_compressed_size
        for point in range(start, end, 4 << 20):
            yield point, min(point + (4 << 20), end) - 1


def bins(row):
    for head in range(row['head_low'], row['head_high'] + 1, 20):
        yield head, min(head + 19, row['head_high'])


def scan_day(day, rows):
    path = OUT / f'{day}.json'
    if path.exists():
        old = json.loads(path.read_text())
        lo, hi = old['day_low'], old['day_high']
        expected = {f'{a}-{z}' for r in rows for a, z in bins(r) if z - 199 <= hi and a >= lo}
        if expected <= old['bin_bounds'].keys():
            return
    url, size, etag = object_for(day)
    with tempfile.TemporaryFile(dir=WORK) as fd, ThreadPoolExecutor(6) as io:
        p, footer = metadata(fd, url, size)
        idx = p.schema.names.index('block_number')
        stats = [p.metadata.row_group(i).column(idx).statistics for i in range(p.num_row_groups)]
        lo, hi = min(s.min for s in stats), max(s.max for s in stats)
        subsets = {pair for r in rows for pair in bins(r) if pair[1] - 199 <= hi and pair[0] >= lo}
        interesting = {b for a, z in subsets for b in range(max(lo, z - 199), min(hi, a) + 1)}
        full = {pair for pair in subsets if lo <= pair[1] - 199 and pair[0] <= hi}
        recipients = defaultdict(set)
        groups = []
        counts = {}
        byte_total = footer
        for i in range(p.num_row_groups):
            if not subsets:
                break
            ranges = list(chunks(p, i))
            for (a, b), data in zip(ranges, io.map(lambda span: get(url, span), ranges)):
                os.pwrite(fd.fileno(), data, a)
                byte_total += len(data)
            batch = p.read_row_group(i, columns=COLUMNS)
            selected = batch.filter(pc.is_in(batch['token_address'], value_set=COINS))
            selected = selected.filter(pc.is_in(selected['block_number'], value_set=pa.array(sorted(interesting), type=pa.int64())))
            blocks = selected['block_number'].to_pylist()
            for block, addr in zip(blocks, selected['to_address'].to_pylist()):
                m = PADDED.fullmatch(addr or '')
                if m:
                    recipients[block].add(bytes.fromhex(m[1]))
            groups.append({'index': i, 'selected_rows': len(blocks), 'projected_bytes': sum(b - a + 1 for a, b in ranges)})
            edge = {}
            for a, z in sorted(subsets):
                unique = set().union(*(recipients[b] for b in range(max(lo, z - 199), min(a, hi) + 1)))
                counts[a, z] = len(unique)
                if (a, z) not in full and len(unique) < LIMIT:
                    edge[a, z] = unique
            if all(counts[b] >= LIMIT for b in full) and (not edge or i >= 1):
                break
        edge_path = WORK / (day + '-edge.json.gz')
        with gzip.open(edge_path, 'wt') as fp:
            json.dump({f'{a}-{z}': [v.hex() for v in sorted(ids)] for (a, z), ids in (edge if subsets else {}).items()}, fp)
        result = dict(day=day, url=url, etag=etag, object_bytes=size, bytes_projected_including_footer=byte_total,
                      day_low=lo, day_high=hi, row_groups=groups, total_row_groups=p.num_row_groups,
                      bin_bounds={f'{a}-{z}': n for (a,z), n in sorted(counts.items())})
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(result, separators=(',', ':')) + '\n')
        tmp.replace(path)
        print(day, len(groups), round(byte_total / 1e6, 1), 'MB', len(full), 'full bins', flush=True)


def combine(rows):
    files = [json.loads(p.read_text()) for p in sorted(OUT.glob('20??-??-??.json'))]
    counts = defaultdict(int)
    edge_files = []
    for f in files:
        for key, n in f['bin_bounds'].items():
            counts[key] = max(counts[key], n)
        edge_files.append(WORK / (f['day'] + '-edge.json.gz'))
    # Store derived cross-midnight unions compactly so a summary-only replay
    # also works without transient lists of public recipient addresses.
    union_path = OUT / 'edge-unions.json'
    fingerprint = hashlib.sha256(json.dumps([(f['day'], f['etag'], len(f['row_groups'])) for f in files]).encode()).hexdigest()
    if edge_files and not all(ep.exists() for ep in edge_files):
        saved = json.loads(union_path.read_text())
        assert saved['source_signature'] == fingerprint
        for key, n in saved['distinct'].items():
            counts[key] = max(counts[key], n)
    edges = defaultdict(set)
    for ep in edge_files:
        if ep.exists():
            with gzip.open(ep, 'rt') as fp:
                for key, ids in json.load(fp).items():
                    if counts[key] < LIMIT:
                        edges[key].update(ids)
    for key, ids in edges.items():
        counts[key] = max(counts[key], len(ids))
    if all(ep.exists() for ep in edge_files):
        union_path.write_text(json.dumps({'source_signature': fingerprint, 'distinct': {k: len(s) for k, s in sorted(edges.items())}}) + '\n')
    from queryscreen.adaptive_rule import scores
    from queryscreen.real_aml_long import proof_interval
    gaps = []
    for n in range(LIMIT, 6760):
        model = scores(n, 10)
        gaps.append(min(v for k, v in model.items() if k != 'boundary') - model['boundary'])
    assert min(gaps) > 0
    broad = proof_interval(6760, 10, 2**160)
    result = [dict(report=r['report'], sha=r['sha'], head_low=r['head_low'], head_high=r['head_high'],
                   lower_bound=min(counts[f'{a}-{z}'] for a, z in bins(r))) for r in rows]
    (OUT / 'certificates.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in result))
    totals = dict(days=len(files), row_groups=sum(len(f['row_groups']) for f in files),
                  projected_bytes_including_footers=sum(f['bytes_projected_including_footer'] for f in files),
                  full_object_bytes=sum(f['object_bytes'] for f in files), constrained=len(rows),
                  verified=sum(r['lower_bound'] >= LIMIT for r in result),
                  min_bound=min(r['lower_bound'] for r in result), unknown_head=sum(r.get('q') == 10 and r['status'] == 'all_addresses_attempted'
                                   for r in map(json.loads, (DATA/'aml-roaster/history.jsonl').read_text().splitlines())) - len(rows),
                  action_certification=dict(q=10, threshold=LIMIT, exact_enumeration=[LIMIT, 6759],
                                            min_enumerated_score_margin=min(gaps), interval_proof=broad))
    (OUT / 'summary.json').write_text(json.dumps(totals, indent=2) + '\n')
    print(totals, flush=True)


def audit_slice():
    # Deterministic overlap with the dual-RPC capture of the first stratified report.
    day = '2026-03-09'
    lo, hi = 24618886, 24619096
    cap = DATA / 'aml-events' / f'{lo}-{hi}.jsonl.gz'
    contracts = set(COINS.to_pylist())
    with gzip.open(cap, 'rt') as fp:
        rpc = {(r['block_number'], r['token_address'], r['to']) for r in map(json.loads, fp)
               if r['token_address'] in contracts}
    url, size, etag = object_for(day)
    with tempfile.TemporaryFile(dir=WORK) as fd, ThreadPoolExecutor(6) as io:
        p, footer = metadata(fd, url, size)
        ranges = list(chunks(p, 0))
        for (a,b), data in zip(ranges, io.map(lambda span: get(url, span), ranges)):
            os.pwrite(fd.fileno(), data, a)
        batch = p.read_row_group(0, columns=COLUMNS)
        tok, block = batch['token_address'], batch['block_number']
        mask = pc.and_(pc.is_in(tok, value_set=COINS), pc.and_(pc.greater_equal(block,lo), pc.less_equal(block,hi)))
        match = batch.filter(mask)
        aws = {(r['block_number'],r['token_address'],'0x' + PADDED.fullmatch(r['to_address'])[1]) for r in match.to_pylist()}
    assert len(aws) > 0 and aws <= rpc
    audit = dict(lo=lo, hi=hi, aws_row_group=0, etag=etag, aws_selected_events=len(match),
                 distinct_block_token_recipient_aws=len(aws), distinct_block_token_recipient_rpc=len(rpc),
                 aws_entries_missing_in_dual_rpc=len(aws-rpc), projected_bytes=footer+sum(b-a+1 for a,b in ranges))
    (OUT / 'rpc-crosscheck.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(audit)


def main():
    arg = argparse.ArgumentParser()
    arg.add_argument('--workers', type=int, default=5)
    arg.add_argument('--summarize', action='store_true')
    arg.add_argument('--audit-slice', action='store_true')
    arg.add_argument('--days', nargs='*')
    opts = arg.parse_args()
    rows = [json.loads(s) for s in (DATA / 'aml-roaster/head-constraints.jsonl').read_text().splitlines()]
    dates = sorted({date.fromisoformat(r['time'][:10]) for r in rows})
    days = opts.days or [d.isoformat() for d in [dates[0] - timedelta(days=1), *dates, dates[-1] + timedelta(days=1)]]
    WORK.mkdir(exist_ok=True, parents=True)
    OUT.mkdir(exist_ok=True, parents=True)
    if opts.audit_slice:
        return audit_slice()
    if not opts.summarize:
        with ThreadPoolExecutor(opts.workers) as pool:
            jobs = [pool.submit(scan_day, d, rows) for d in days]
            for f in as_completed(jobs):
                f.result()
    combine(rows)


if __name__ == '__main__':
    main()
