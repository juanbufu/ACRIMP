"""Check canonical block anchors and resolver event receipts with an independent gateway."""
import json
from pathlib import Path
from boundaries import ROOT, rpc
from screening.binding_workloads.ens_events import FIRST, STOP, RESOLVERS, ADDR, MULTI, VERSION

def run():
    path=ROOT/"archive-check"
    path.mkdir(exist_ok=True)
    for b in (FIRST-1,FIRST,STOP-1):
        target=path/f"block-{b}.json"
        if not target.exists():
            block=rpc("eth_getBlockByNumber",[hex(b),False])
            assert int(block["number"],16)==b
            target.write_text(json.dumps({k:block[k] for k in ("number","hash","stateRoot","timestamp","parentHash")}))
    # Fixed compact historical event queries independent from trace capture.
    for start in range(FIRST,STOP,5000):
        target=path/f"logs-{start}.json"
        if target.exists():continue
        logs=rpc("eth_getLogs",[dict(address=sorted(RESOLVERS),topics=[[ADDR,MULTI,VERSION]],
                  fromBlock=hex(start),toBlock=hex(min(STOP,start+5000)-1))])
        assert all(start<=int(x["blockNumber"],16)<min(STOP,start+5000) for x in logs)
        target.write_text(json.dumps(logs,separators=(",",":")))
        print(start,len(logs),flush=True)

if __name__=="__main__":run()
