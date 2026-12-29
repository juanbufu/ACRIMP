"""Check both boundary states for the union of observed read and write keys."""
from collections import Counter
from pathlib import Path
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[2]))
from screening.binding_workloads.ens_events import ADDR, MULTI, VERSION, FIRST, STOP, RESOLVERS, decode_log

ENDPOINT="https://mainnet.gateway.tenderly.co"
MC="0xca11bde05977b3631167028862be2a173976ca11"
CACHE=ROOT/"boundary-batches"
CACHE.mkdir(exist_ok=True)
JOURNAL=ROOT/"boundary-requests.jsonl"

def rpc(method,params):
    with (ROOT/"archive-serial.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return single_rpc(method,params)

def single_rpc(method,params):
    # Leave room below the limit advertised by this gateway across all collectors.
    for n in range(3):
        delay=10
        if JOURNAL.exists():
            last=json.loads(JOURNAL.read_text().splitlines()[-1])
            if last.get("next_at"):
                delay=max(0,last["next_at"]-time.time())
        time.sleep(delay)
        msg={"jsonrpc":"2.0","id":1,"method":method,"params":params}
        with tempfile.TemporaryDirectory() as td:
            headers=Path(td)/"headers"
            proc=subprocess.run(["curl","-sS","--max-time","60","-D",str(headers),"-w","\n%{http_code}",
                "-H","Content-Type: application/json","--data-binary",json.dumps(msg),ENDPOINT],capture_output=True)
            payload,_,code=proc.stdout.rpartition(b"\n")
            meta={}
            for line in headers.read_text().splitlines():
                if ":" in line:
                    k,v=line.split(":",1)
                    meta[k.lower()]=v.strip()
        status=int(code or 0)
        reply=json.loads(payload) if status==200 else {}
        error=reply.get("error",{})
        overloaded=status in (429,503,529,0) or error.get("code")==429 or "rate limit" in str(error).lower()
        next_at=time.time()+10
        if overloaded: next_at=max(next_at,time.time()+max(60*(2**n),int(meta.get("retry-after",0))))
        remaining=int(meta.get("x-tdly-remaining",100))
        if remaining<=max(2,int(meta.get("x-tdly-limit",0))*0.4):
            next_at=max(next_at,float(meta.get("x-tdly-reset-timestamp",0))/1000+2)
        with JOURNAL.open("a") as f:
            print(json.dumps({"utc":datetime.now(timezone.utc).isoformat(),"method":method,"status":status,"error":error,"limit":meta.get("x-tdly-limit"),"remaining":meta.get("x-tdly-remaining"),"next_at":next_at}),file=f)
        if overloaded and n!=2:continue
        if proc.returncode or status!=200 or error or "result" not in reply:raise RuntimeError((status,error,payload[:250]))
        return reply["result"]

def word(n):
    return int(n).to_bytes(32,"big")

def batch(keys,block):
    calls=[]
    for addr,node in keys:
        call=bytes.fromhex("3b3b57de"+node[2:])
        calls.append(word(int(addr,16))+word(0)+word(96)+word(len(call))+call.ljust(64,b"\0"))
    head=32*len(keys)
    offsets=[]
    for call in calls:
        offsets.append(word(head))
        head+=len(call)
    args=word(32)+word(len(calls))+b"".join(offsets+calls)
    raw=rpc("eth_call",[{"to":MC,"data":"0x82ad56cb"+args.hex()},hex(block)])
    buf=bytes.fromhex(raw[2:])
    def read(pos): return int.from_bytes(buf[pos:pos+32],"big")
    start=read(0)
    assert start==32 and read(start)==len(keys)
    rows=[]
    for i,(addr,node) in enumerate(keys):
        offset=start+32+read(start+32*(i+1))
        assert read(offset)==1
        val=offset+read(offset+32)
        assert read(val)==32 and read(val+32)<2**160 and val+64<=len(buf)
        rows.append(dict(resolver=addr,node=node,value="0x"+buf[val+44:val+64].hex()))
    return dict(block=block,rows=rows,result=raw)

def keys_so_far():
    keys=set()
    last=None
    for page in sorted((ROOT/"pages").glob("*.json")):
        blocks=json.loads(page.read_bytes())
        last=blocks[-1]["header"]["number"]
        for b in blocks:
            for f in b.get("traces",[]):
                a=f.get("action",{})
                s=a.get("input","")
                if a.get("to") in RESOLVERS and s.startswith("0x3b3b57de") and len(s)==74:
                    keys.add((a["to"],"0x"+s[10:]))
            for log in b.get("logs",[]):
                if log["address"] in RESOLVERS and log["topics"][0] in (ADDR,MULTI,VERSION):
                    w=decode_log(log,Counter())
                    if w:keys.add((w["resolver"],w["node"]))
    for file in sorted((ROOT/"archive-check").glob("logs-*.json")):
        for log in json.loads(file.read_bytes()):
            w=decode_log(log,Counter())
            if w:keys.add((w["resolver"],w["node"]))
    ch_reads=ROOT/"ch"/"reads.jsonl"
    independent_logs_complete=all((ROOT/"archive-check"/f"logs-{b}.json").exists() for b in range(FIRST,STOP,5000))
    if ch_reads.exists():
        for line in ch_reads.read_text().splitlines():
            row=json.loads(line)
            s=row["input"]
            if len(s)==74:
                keys.add((row["to_address"].lower(),"0x"+s[10:].lower()))
    return keys,last==STOP-1 or (ch_reads.exists() and independent_logs_complete)

def main():
    existing={b:{} for b in (FIRST-1,STOP-1)}
    for p in sorted(CACHE.glob("*.json")):
        r=json.loads(p.read_text())
        for row in r["rows"]:
            existing[r["block"]][row["resolver"],row["node"]]=row
    while True:
        keys,done=keys_so_far()
        for b,entries in existing.items():
            missing=sorted(keys-entries.keys())
            subset=missing[:384]
            if len(subset)<384 and not done or not subset:continue
            result=batch(subset,b)
            signature=hashlib.sha256(json.dumps(subset).encode()).hexdigest()[:16]
            p=CACHE/f"{b}-{signature}.json"
            temp=p.with_suffix(".part")
            temp.write_text(json.dumps(result,separators=(",",":")))
            temp.replace(p)
            for row in result["rows"]:
                entries[row["resolver"],row["node"]]=row
            print("verified",b,len(entries),flush=True)
        if done and all(keys<=m.keys() for m in existing.values()):
            for b,rows in existing.items():
                name="initial" if b==FIRST-1 else "final"
                (ROOT/f"{name}.json").write_text(json.dumps([rows[k] for k in sorted(keys)],separators=(",",":")))
            return
        if not done and all(len(keys-m.keys())<384 for m in existing.values()):time.sleep(15)

if __name__=="__main__": main()
