"""Offline validation; --capture retrieves missing SQD lines and two historical code snapshots."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
from pathlib import Path
import subprocess
import sys
from eth_hash.auto import keccak

HERE = Path(__file__).resolve().parent
PORTAL = "https://portal.sqd.dev/datasets/ethereum-mainnet/stream"
RPC = "https://rpc.mevblocker.io"
POH = "0xc5e9ddebb09cd64dfacab4011a0d5cedaf7c9bdb"
UBI = "0xdd1ad9a21ce722c151a836373babe42c868ce9a4"
BATCHER = "0x82458d1c812d7c930bb3229c9e159cbabd9aa8cb"
IMPL = "0x45574741ce337505359cca0d80fa810f49158793"
CODES = {"poh":POH,"ubi":IMPL,"wrapper":BATCHER}
BOUNDS = (13_400_000,13_420_000,13_600_000)
SPANS = [(lo,lo+4999) for lo in range(BOUNDS[0],BOUNDS[-1],5000)]

def selector(sig):
    return "0x"+keccak(sig.encode()).hex()[:8]

def fetch(url,payload):
    return subprocess.check_output(["curl","--compressed","-fsSL","--max-time","40","--retry-all-errors",
                                    "--retry","3","--retry-delay","1","-H","Content-Type: application/json",
                                    "--data-binary","@-",url],input=json.dumps(payload).encode())

def segment_file(span):
    return HERE/"segments"/f"{span[0]}-{span[1]}.jsonl.gz"

def capture(span):
    path = segment_file(span)
    if path.exists():
        return
    lo,hi = span
    raw = bytearray()
    while lo<=hi:
        req = dict(type="evm",fromBlock=lo,toBlock=hi,
                   fields={"block":{"number":True,"hash":True},
                           "transaction":{"transactionIndex":True,"status":True,"hash":True},
                           "trace":dict.fromkeys(["transactionIndex","traceAddress","type","callFrom","callTo",
                                                 "callInput","callResultOutput","error"],True)},
                   traces=[dict(callTo=[POH],callSighash=[selector("executeRequest(address)")],parents=True,transaction=True),
                           dict(callFrom=[UBI],callTo=[POH],callSighash=[selector("isRegistered(address)")],
                                parents=True,transaction=True)])
        response=fetch(PORTAL,req)
        numbers=[json.loads(line)["header"]["number"] for line in response.splitlines()]
        assert numbers==sorted(set(numbers)) and lo<=numbers[0]<=numbers[-1]<=hi
        raw.extend(response.rstrip(b"\n")+b"\n")
        lo=numbers[-1]+1
    path.write_bytes(gzip.compress(bytes(raw),mtime=0))

def capture_code():
    out=HERE/"contracts"/"historical-runtime.json.gz"
    if out.exists(): return
    rows={}
    for name,addr in CODES.items():
        rows[name]={}
        for bn in (BOUNDS[0],BOUNDS[2]-1):
            r=json.loads(fetch(RPC,dict(id=1,jsonrpc="2.0",method="eth_getCode",params=[addr,hex(bn)])))
            rows[name][str(bn)]=r["result"]
    out.write_bytes(gzip.compress(json.dumps(rows).encode(),mtime=0))

def jsonfile(path):
    with gzip.open(path,"rt") as stream: return json.load(stream)

def main():
    if "--capture" in sys.argv:
        with ThreadPoolExecutor(3) as pool: list(pool.map(capture,SPANS))
        capture_code()
    runtime=jsonfile(HERE/"contracts"/"historical-runtime.json.gz")
    contract_info={}
    for name,addr in CODES.items():
        verified=jsonfile(HERE/"contracts"/f"{name}.json.gz")
        assert verified["is_verified"] and len(verified["deployed_bytecode"])>2
        assert all(verified["deployed_bytecode"].lower()==code.lower() for code in runtime[name].values())
        contract_info[name]=dict(address=addr,name=verified["name"],blockscout_verified=True,
              blockscout_fully_verified=verified["is_fully_verified"],runtime_keccak256=keccak(
                  bytes.fromhex(verified["deployed_bytecode"][2:])).hex())
    selected={}
    for idx,file in enumerate(("window.json.gz","window-ext.json.gz")):
        for block in jsonfile(HERE.parent/file):
            bn=block["header"]["number"]
            slots={(d["transactionIndex"],d["key"]):d for d in block["diffs"]}
            changed_txs={tx for tx,_ in slots}
            for tx,path,inp,ok,out in block["calls"]:
                if not ok or inp[:10]!=selector("isRegistered(address)") or tx not in changed_txs: continue
                key=inp[-40:]
                slot="0x"+keccak(bytes.fromhex(key).rjust(32,b"\0")+(9).to_bytes(32,"big")).hex()
                diff=slots[tx,slot]
                assert ((int(diff.get("prev","0x0"),16)>>8)&255,(int(diff.get("next","0x0"),16)>>8)&255)==(0,1)
                assert path==[1,0,0] and int(out,16)==1 and (bn,tx) not in selected
                selected[bn,tx]=(idx,block["header"]["hash"],key)
    counts=Counter()
    witness=[]
    for span in SPANS:
        with gzip.open(segment_file(span),"rt") as raw:
            numbers=[]
            for line in raw:
                block=json.loads(line);bn=block["header"]["number"];numbers.append(bn)
                for tx in block.get("transactions",[]):
                    ti=tx["transactionIndex"]
                    if (bn,ti) not in selected:continue
                    idx,bh,key=selected.pop((bn,ti))
                    assert block["header"]["hash"]==bh and tx["status"]==1
                    ts={tuple(f["traceAddress"]):f for f in block["traces"] if f["transactionIndex"]==ti}
                    def verify(path,callee,sig,address=None):
                        t=ts[path];a=t["action"]
                        assert not t.get("error") and a["to"]==callee and a["input"][:10]==selector(sig)
                        if address: assert a["input"][10:]=="0"*24+address
                    verify((),BATCHER,"batchSend(address[],uint256[],bytes[])")
                    verify((0,),POH,"executeRequest(address)",key)
                    verify((1,),UBI,"startAccruing(address)",key)
                    verify((1,0),IMPL,"startAccruing(address)",key)
                    verify((1,0,0),POH,"isRegistered(address)",key)
                    assert ts[1,0,0]["action"]["from"]==UBI and int(ts[1,0,0]["result"]["output"],16)==1
                    counts[idx]+=1
                    witness.append({"block":bn,"tx_index":ti,"hash":tx["hash"],"wallet":key})
            assert numbers==sorted(set(numbers)) and numbers[-1]==span[1] and numbers[0]>=span[0]
    assert not selected and counts=={0:5,1:492}
    summary=dict(windows=[dict(start=BOUNDS[i],end_exclusive=BOUNDS[i+1],mixed_transactions=n) for i,n in sorted(counts.items())],
                 checked_transactions=len(witness),order_failures=0,contracts=contract_info)
    (HERE/"summary.json").write_text(json.dumps(summary,indent=2)+"\n")
    (HERE/"transactions.jsonl.gz").write_bytes(gzip.compress("".join(json.dumps(w)+"\n" for w in witness).encode(),mtime=0))
    print(json.dumps(summary))
if __name__=="__main__": main()
