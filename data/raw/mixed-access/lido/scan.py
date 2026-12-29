"""Screen actual Lido WithdrawalQueue claims in the complete locally available Ethereum log days."""
import glob
import json
from collections import Counter, defaultdict
from pathlib import Path
import xml.etree.ElementTree as ET
import duckdb

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent
DIRECT = "0x889edc2edab5f40e902b864ad4d7ade8e412f9b1"
CLAIM = "0x6ad26c5e238e7d002799f9a5db07e81ef14e37386ae03496d7a7ef04713e145b"
FINAL = "0x197874c72af6a06fb0aa4fab45fd39c7cb61ac0992159872dc3295207da7e9eb"
REQUEST = "0xf0cb471f23fb74ea44b8252eb1881a2dca546288d9f6e90d1a0e82fe0ed342ab"
db = duckdb.connect()
db.execute("set threads=2")
sources = {}
for f in (ROOT/'work/real-access/eth').glob('*.xml'):
    for c in ET.parse(f).getroot().findall('{*}Contents'):
        key = c.findtext('{*}Key')
        local = f.parent / key.rsplit('/', 1)[-1]
        if local.is_file() and local.stat().st_size == int(c.findtext('{*}Size')):
            sources[local] = key
sources[ROOT / 'work/real-chain/day.logs.parquet'] = 'v1.0/eth/logs/date=2025-06-01/part-00000-b650fcbd-aaea-4b65-bc44-bcf4e43cd597-c000.snappy.parquet'
evidence = []
summary = {}
for f, key in sources.items():
    query = """select date, block_number, transaction_index, transaction_hash, log_index, topics, data
    from read_parquet(?) where address=? and topics[1] in (?,?,?) order by block_number, transaction_index, log_index"""
    rows = db.execute(query, [str(f), DIRECT, CLAIM, FINAL, REQUEST]).fetchall()
    by_tx = defaultdict(list)
    types = Counter()
    for date, b, ix, tx, li, topics, data in rows:
        types[topics[0]] += 1
        evidence.append(dict(day=date, block=b, tx_index=ix, tx=tx, log_index=li, topics=topics, data=data))
        if topics[0] == CLAIM:
            by_tx[tx].append(int(topics[1],16))
    assert all(len(ids) == len(set(ids)) for ids in by_tx.values())
    q = [len(ids) for ids in by_tx.values()]
    summary[date] = dict(source='https://aws-public-blockchain.s3.us-east-2.amazonaws.com/'+key,
                         claiming_txs=len(q), histogram=dict(sorted(Counter(q).items())),
                         requests_created=types[REQUEST], requests_claimed=types[CLAIM], finalizations=types[FINAL])
evidence.sort(key=lambda r: (r['block'], r['log_index']))
(OUT/'observed-events.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in evidence))
(OUT/'screen.json').write_text(json.dumps(dict(sorted(summary.items())), indent=2)+'\n')
print([(d, r['claiming_txs'], max(r['histogram'])) for d,r in sorted(summary.items())])
