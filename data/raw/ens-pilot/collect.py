"""Download one predeclared interval, serially, and resume from checked pages."""
import json
import time
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIRST, LAST = 18_010_000, 18_059_999
RESOLVERS = ["0x4976fb03c32e5b8cfe2b6ccb31c09ba78ebaba41", "0x231b0ee14048e9dccd1d247744d114a4eb5e8e63"]
ENDPOINT = "https://portal.sqd.dev/datasets/ethereum-mainnet/finalized-stream"
PAUSE = 25
def fields(names):
    return dict.fromkeys(names.split(), True)

def request_page(cursor):
    query = {
        "type": "evm", "fromBlock": cursor, "toBlock": LAST,
        "fields": {
            "block": fields("number hash timestamp"),
            "transaction": fields("transactionIndex hash status"),
            "trace": fields("transactionIndex traceAddress type callType callFrom callTo callInput callResultOutput error revertReason"),
            "log": fields("logIndex transactionIndex transactionHash address data topics"),
        },
        "traces": [{"callTo": RESOLVERS, "callSighash": ["0x3b3b57de"], "transaction": True, "parents": True}],
        "logs": [{"address": RESOLVERS,"transaction":True}],
    }
    for attempt in range(3):
        stamp = datetime.now(timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as td:
            hdr, body = Path(td)/"headers", Path(td)/"body"
            proc = subprocess.run(["curl","--silent","--show-error","--compressed","--max-time","85",
                "-D",str(hdr),"-o",str(body),"-w","%{http_code}","-H","Content-Type: application/json",
                "--data-binary",json.dumps(query),ENDPOINT], capture_output=True)
            status = 0 if proc.returncode else int(proc.stdout)
            data = body.read_bytes() if body.exists() else proc.stderr
            retry = 0
            if hdr.exists():
                for line in hdr.read_text().splitlines():
                    if line.lower().startswith("retry-after:"):
                        retry = int(line.split(":",1)[1].strip())
        with (ROOT / "requests.jsonl").open("a") as f:
            print(json.dumps(dict(utc=stamp, cursor=cursor, status=status, retry_after=retry, size=len(data))), file=f)
        if status == 200:
            return [json.loads(line) for line in data.splitlines() if line.strip()]
        if status not in (0, 429, 502, 503, 504, 529) or attempt==2:
            raise RuntimeError((status, data[:500]))
        delay = max(retry,60*2**attempt)
        print("Backoff", status, delay, flush=True)
        time.sleep(delay)

def main():
    pages = ROOT / "pages"
    pages.mkdir(exist_ok=True)
    cursor=FIRST
    for path in sorted(pages.glob("*.json")):
        if int(path.stem)!=cursor:
            raise ValueError("Discontinuous saved pages: "+str(path))
        cursor=json.loads(path.read_bytes())[-1]["header"]["number"]+1
    journal = ROOT / "requests.jsonl"
    if journal.exists():
        previous=json.loads(journal.read_text().splitlines()[-1])
        if previous["status"] in (429, 529, 502, 503, 504, 0):
            elapsed=datetime.now(timezone.utc).timestamp()-datetime.fromisoformat(previous["utc"]).timestamp()
            time.sleep(max(0, max(60, previous["retry_after"])-elapsed))
    while cursor <= LAST:
        time.sleep(PAUSE)
        rows=request_page(cursor)
        numbers=[r["header"]["number"] for r in rows]
        assert numbers and numbers==sorted(set(numbers)) and cursor<=numbers[0]<=numbers[-1]<=LAST
        target=pages/f"{cursor}.json"
        tmp=target.with_suffix(".part")
        tmp.write_text(json.dumps(rows,separators=(",",":")))
        tmp.replace(target)
        cursor=numbers[-1]+1
        print("covered to",cursor-1,flush=True)

if __name__=="__main__":
    main()
