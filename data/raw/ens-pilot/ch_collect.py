"""Resume a frozen Ethereum trace query on CryptoHouse with one bounded query at a time."""
from datetime import datetime, timezone
from pathlib import Path
import json
import subprocess
import tempfile
import time

from boundaries import ROOT, RESOLVERS, FIRST, STOP

CH = ROOT/"ch"
CH.mkdir(exist_ok=True)
COLS="block_number,block_hash,transaction_hash,transaction_index,trace_address,trace_type,call_type,error,status,from_address,to_address,input,output"
ADDRESSES="("+",".join("'"+v+"'" for v in sorted(RESOLVERS))+")"
WHERE=f"block_number >= {FIRST} AND block_number < {STOP}"
JOURNAL=CH/"requests.jsonl"

def query(name,sql):
    target=CH/(name+".jsonl")
    if target.exists():
        return [json.loads(line) for line in target.read_text().splitlines()]
    sql+=" FORMAT JSONEachRow"
    for attempt in range(3):
        if JOURNAL.exists():
            last=json.loads(JOURNAL.read_text().splitlines()[-1])
            time.sleep(max(0,last["next_at"]-time.time()))
        with tempfile.TemporaryDirectory() as td:
            dest=Path(td)/"result"
            hdr=Path(td)/"header"
            p=subprocess.run(["curl","-sS","--compressed","--max-time","110","-D",str(hdr),"-o",str(dest),"-w","%{http_code}",
                              "--data-binary","@-","https://crypto-clickhouse.clickhouse.com/?user=crypto"],input=sql.encode(),capture_output=True)
            status=int(p.stdout or 0)
            raw=dest.read_bytes() if dest.exists() else b""
            meta={k.lower():v.strip() for k,v in (s.split(":",1) for s in hdr.read_text().splitlines() if ":" in s)}
        busy=status in (0,429,502,503,504,529)
        with JOURNAL.open("a") as journal:
            now=time.time()
            print(json.dumps(dict(name=name,status=status,bytes=len(raw),utc=datetime.now(timezone.utc).isoformat(),
                      next_at=now+(max(60*2**attempt,int(meta.get("retry-after") or 0)) if busy else 10))),file=journal)
        if busy and attempt!=2:continue
        if status!=200:raise RuntimeError((status,raw[:600]))
        rows=[json.loads(line) for line in raw.splitlines()]
        temp=target.with_suffix(".part")
        temp.write_bytes(raw)
        temp.replace(target)
        print(name,len(rows),len(raw),flush=True)
        return rows

def combined(tag,make_sql):
    target=CH/(tag+".jsonl")
    if target.exists():
        return [json.loads(line) for line in target.read_text().splitlines()]
    rows=[]
    step=1500 if tag=="logs" else 7500
    for lo in range(FIRST,STOP,step):
        hi=min(STOP,lo+step)
        expr=make_sql(lo,hi)
        if expr is not None:
            rows.extend(query(f"{tag}-{lo}",expr))
    tmp=target.with_suffix(".part")
    with tmp.open("w") as out:
        for row in rows:print(json.dumps(row,separators=(",",":")),file=out)
    tmp.replace(target)
    return rows

def main():
    def scan(kind,lo,hi):
        portion=f"block_number >= {lo} AND block_number < {hi}"
        if kind=="reads":
            return f"SELECT {COLS} FROM ethereum.traces FINAL PREWHERE {portion} AND to_address IN {ADDRESSES} WHERE startsWith(input,'0x3b3b57de') ORDER BY block_number,transaction_index,trace_address"
        return f"SELECT block_number,block_hash,transaction_hash,transaction_index,log_index,address,data,splitByChar(',',topics) AS topics FROM ethereum.logs FINAL PREWHERE {portion} AND address IN {ADDRESSES} ORDER BY block_number,log_index"
    reads=combined("reads",lambda lo,hi:scan("reads",lo,hi))
    logs=combined("logs",lambda lo,hi:scan("logs",lo,hi))
    while not (CH/"blocks.jsonl").exists():time.sleep(5)
    blocks=[json.loads(x) for x in (CH/"blocks.jsonl").read_text().splitlines()]
    if len(blocks)!=STOP-FIRST or any(b['parent_hash']!=a['block_hash'] for a,b in zip(blocks,blocks[1:])):
        raise ValueError("blocks are discontinuous")
    def selected(kind,lo,hi):
        select=reads if kind=="frames" else reads+logs
        positions=sorted({(int(r['block_number']),int(r['transaction_index'])) for r in select if lo<=int(r['block_number'])<hi})
        if not positions:return None
        targets="("+",".join(f"({b},{t})" for b,t in positions)+")"
        table, cols=("traces",COLS) if kind=="frames" else ("transactions","block_number,block_hash,hash AS transaction_hash,transaction_index,receipt_status AS status")
        return f"SELECT {cols} FROM ethereum.{table} FINAL PREWHERE block_number>={lo} AND block_number<{hi} AND (block_number,transaction_index) IN {targets} ORDER BY block_number,transaction_index"
    txs=combined("txs",lambda lo,hi:selected("txs",lo,hi))
    frames=combined("frames",lambda lo,hi:selected("frames",lo,hi))
    hashes={r["transaction_hash"] for r in reads}
    assert hashes=={r['transaction_hash'] for r in frames}
    assert {r['transaction_hash'] for r in txs} == hashes | {r['transaction_hash'] for r in logs}

if __name__=="__main__":main()
