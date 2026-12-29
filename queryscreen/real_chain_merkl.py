"""Extract Merkl's complete June 1 direct claim calls. Requires DuckDB and pycryptodome."""
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import duckdb
from Crypto.Hash import keccak

REPO=Path(__file__).resolve().parents[1]
OUT=REPO/'data/raw/real-access/chain-batch'
WORK=REPO/'work/real-chain'
DIST='0x3ef3d8ba38ebe18db133cec108f4d14ce00dd9ae'
DAY='2025-06-01'


def digest(data):
    return keccak.new(digest_bits=256,data=data).digest()


def hexsig(sig):
    return '0x'+digest(sig.encode()).hex()


def decode_claim(payload):
    data=bytes.fromhex(payload[10:])
    def number(p):
        if p<0 or p+32>len(data):raise ValueError('out of bounds')
        return int.from_bytes(data[p:p+32],'big')
    def words(p):
        width=number(p)
        if p+32+32*width>len(data):raise ValueError('bad array length')
        return [data[j:j+32] for j in range(p+32,p+32+32*width,32)]
    users,tokens,amounts=[words(number(i*32)) for i in range(3)]
    start=number(96)
    paths=[words(start+32+int.from_bytes(p,'big')) for p in words(start)]
    assert len(users)==len(tokens)==len(amounts)==len(paths)>0
    roots=[]
    for user,token,amount,proof in zip(users,tokens,amounts,paths):
        h=digest(user+token+amount)
        for sibling in proof:h=digest(b''.join(sorted((h,sibling))))
        roots.append('0x'+h.hex())
    return ['0x'+u[12:].hex() for u in users],['0x'+t[12:].hex() for t in tokens],roots


def write_gz(name,rows):
    with gzip.GzipFile(OUT/name,mode='wb',mtime=0) as f:
        for r in rows:f.write((json.dumps(r,separators=(',',':'))+'\n').encode())


def run():
    c=duckdb.connect()
    sql="select block_number, epoch(block_timestamp)::bigint ts,transaction_hash,log_index,lower(topics[1]),topics,data from read_parquet(?) where lower(address)=? order by block_number,log_index"
    claim_topic=hexsig('Claimed(address,address,uint256)')
    update_topic=hexsig('TreeUpdated(bytes32,bytes32,uint48)')
    users_by_tx=defaultdict(list);updates=[]
    logs=c.execute(sql,[str(WORK/'day.logs.parquet'),DIST]).fetchall()
    for block,ts,tx,i,topic,topics,data in logs:
        if topic==claim_topic:
            users_by_tx[tx].append(('0x'+topics[1][-40:], '0x'+topics[2][-40:]))
        elif topic==update_topic:
            updates.append(dict(block=block,time=ts,tx=tx,root=data[:66],ipfs=data[66:130],active_at=int(data[130:],16)))
        else:raise ValueError('Unmodeled event: '+topic)
    prior=json.loads((OUT/'prior-roots.json').read_text())['logs']
    roots_before=[dict(block=int(r['blockNumber'],16),time=int(r['timeStamp'],16),tx=r['transactionHash'],root=r['data'][:66],active_at=int(r['data'][130:],16)) for r in prior]
    timeline=sorted(roots_before+updates,key=lambda r:r['block'])
    txs=c.execute("select hash, lower(from_address),lower(input),receipt_status,block_number,epoch(block_timestamp)::bigint ts,transaction_index from read_parquet(?) where lower(to_address)=? order by block_number,transaction_index",[str(WORK/'day.transactions.parquet'),DIST]).fetchall()
    successful=[];failed=[];direct_raw=[]
    for tx,user,payload,status,block,ts,idx in txs:
        if payload[:10]!=hexsig('claim(address[],address[],uint256[],bytes32[][])')[:10]:
            assert tx in {u['tx'] for u in updates}
            continue
        addresses,tokens,proof_roots=decode_claim(payload)
        record=dict(tx=tx,caller=user,block=block,time=ts,tx_index=idx,addresses=sorted(set(addresses)),entries=len(addresses),unique_addresses=len(set(addresses)))
        direct_raw.append(dict(tx=tx,input=payload,status=status))
        active=[r for r in timeline if r['block']<=block and r['active_at']<=ts][-1]['root']
        if status:
            assert set(proof_roots)=={active}
            assert list(zip(addresses,tokens))==users_by_tx[tx]
            successful.append(dict(**record,verified_root=active))
        else:failed.append(record)
    ids={r['tx'] for r in successful}
    indirect={tx:v for tx,v in users_by_tx.items() if tx not in ids}
    all_logs=[dict(block=b,ts=t,tx=tx,log_index=i,topics=topics,data=data) for b,t,tx,i,_,topics,data in logs]
    write_gz('direct-calldata.jsonl.gz',direct_raw)
    write_gz('contract-logs.jsonl.gz',all_logs)
    for name,rows in [('verified-accesses',successful),('reverted-accesses',failed),('updates',updates)]:
        (OUT/(name+'.jsonl')).write_text(''.join(json.dumps(row)+'\n' for row in rows))
    count=lambda field:dict(Counter(r[field] for r in successful))
    summary=dict(day=DAY,contract=DIST,source='complete AWS mainnet daily transactions + logs, all row groups',
        successful_direct=len(successful),reverted_direct=len(failed),successful_claim_tx_all=len(users_by_tx),
        verified_leaves=sum(r['entries'] for r in successful),direct_entries_frequency=count('entries'),
        direct_addresses_frequency=count('unique_addresses'),distinct_direct_users=len({a for r in successful for a in r['addresses']}),
        indirect_tx=len(indirect),indirect_distinct_addrs_per_tx=dict(Counter(len(set(a for a,_ in users)) for users in indirect.values())),
        root_updates=len(updates),served_roots=count('verified_root'))
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))


if __name__=='__main__':run()
