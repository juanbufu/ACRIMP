"""Real Ethereum stablecoin days for adaptive query experiments."""
import gzip
import hashlib
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, time, timezone
from pathlib import Path
from xml.etree import ElementTree

from queryscreen.bootstrap import DATA, ROOT


TRAIN_DAY = '2022-04-01'
TEST_DAYS = ('2022-04-08', '2022-04-15')
CONFIRM_DAYS = ('2022-04-22', '2022-04-29')
SHIFT_DAY = '2022-05-06'
DAY_DIR = ROOT / 'data/raw/adaptive-windows'
COINS = {
    '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48': 'USDC',
    '0xdac17f958d2ee523a2206206994597c13d831ec7': 'USDT',
    '0x6b175474e89094c44da98b954eedeac495271d0f': 'DAI',
}
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'


def load_day(day):
    if day == TRAIN_DAY:
        stream = (DATA / 'aws-hop-sample' / day / 'stablecoin-day-events.jsonl').open('rb')
    elif day in (*TEST_DAYS, *CONFIRM_DAYS, SHIFT_DAY):
        stream = gzip.open(DAY_DIR / f'{day}.jsonl.gz', 'rb')
    else:
        raise ValueError(f'Unknown experiment date: {day}')
    with stream:
        rows = [json.loads(line) for line in stream]
    rows.sort(key=lambda r: (r['block_number'], r['log_index']))
    return rows


def extract(day):
    """Parse every row group of an already downloaded public day object."""
    import duckdb  # Only needed for acquisition, not benchmark replay.

    if day not in (*TEST_DAYS, *CONFIRM_DAYS, SHIFT_DAY):
        raise ValueError('Extraction only supports the scheduled post-training dates')
    downloads = ROOT / 'work/adaptive-windows'
    listing = ElementTree.parse(downloads / f'{day}.xml')
    assert listing.findtext('{*}KeyCount') == '1'
    assert listing.findtext('{*}IsTruncated') == 'false'
    object_key = listing.findtext('./{*}Contents/{*}Key')
    assert object_key.startswith(f'v1.0/eth/logs/date={day}/')
    source = downloads / f'{day}.parquet'
    assert source.stat().st_size == int(listing.findtext('./{*}Contents/{*}Size'))
    db = duckdb.connect()
    db.execute("SET TimeZone='UTC'")
    raw_total, raw_min, raw_max = db.execute(
        'SELECT count(*), min(block_number), max(block_number) FROM read_parquet(?)',
        [str(source)]).fetchone()
    # First select by contract alone. Then check event signature and ABI shape in Python.
    result = db.execute(
        'SELECT block_number, epoch(block_timestamp)::BIGINT, lower(block_hash), '
        'lower(transaction_hash), log_index, lower(address), topics, data '
        'FROM read_parquet(?) WHERE lower(address) IN (?, ?, ?) ORDER BY block_number, log_index',
        [str(source), *COINS])
    stats = Counter()
    receivers, identities = set(), set()
    start = int(datetime.combine(date.fromisoformat(day), time(), timezone.utc).timestamp())
    DAY_DIR.mkdir(parents=True, exist_ok=True)
    target = DAY_DIR / f'{day}.jsonl.gz'
    temp = target.with_suffix('.partial')
    with temp.open('wb') as output, gzip.GzipFile(filename='', mode='wb', fileobj=output,
                                                    compresslevel=3, mtime=0) as out:
        while batch := result.fetchmany(8192):
            for block, ts, block_hash, tx, pos, coin, topics, data in batch:
                assert start <= ts < start + 86400
                if not topics or topics[0].lower() != TRANSFER:
                    continue
                # All three fixed contracts use canonical padded address topics.
                assert len(topics) == 3 and re.fullmatch(r'0x[0-9a-fA-F]{64}', data)
                assert all(re.fullmatch(r'0x0{24}[0-9a-fA-F]{40}', t) for t in topics[1:])
                assert re.fullmatch(r'0x[0-9a-f]{64}', tx) and re.fullmatch(r'0x[0-9a-f]{64}', block_hash)
                assert (tx, pos) not in identities and pos >= 0
                identities.add((tx, pos))
                row = dict(chain_id=1, block_number=block, timestamp=ts, block_hash=block_hash,
                           transaction_hash=tx, log_index=pos, token_address=coin,
                           value=str(int(data, 16)))
                row['from'] = '0x' + topics[1][-40:].lower()
                row['to'] = '0x' + topics[2][-40:].lower()
                receivers.add(row['to'])
                stats[COINS[coin]] += 1
                out.write(json.dumps(row, separators=(',', ':')).encode() + b'\n')
    assert set(stats) == set(COINS.values())
    temp.replace(target)
    meta = dict(source_url='https://aws-public-blockchain.s3.us-east-2.amazonaws.com/' + object_key,
                parquet_bytes=source.stat().st_size,
                parquet_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                source_log_rows=raw_total, source_log_block_range=[raw_min, raw_max],
                token_events=stats, receiver_count=len(receivers), event_count=len(identities),
                derived_file=target.name, derived_sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    (DAY_DIR / f'{day}.json').write_text(json.dumps(meta, indent=2) + '\n')
    return meta


if __name__ == '__main__':
    for requested_day in sys.argv[1:]:
        print(json.dumps(extract(requested_day)), flush=True)
