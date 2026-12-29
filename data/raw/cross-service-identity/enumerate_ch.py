"""Enumerate event IDs by bounded block ranges on CryptoHouse."""
from acquire import ADD, DEPLOY, POH, OUT, save
from enumerate import EVID
import subprocess,json,time

def census():
    path=OUT/'candidate-events.json.gz'
    if path.exists():return
    result={}
    bounds=[DEPLOY,*range(12_200_000,13_600_001,200_000)]
    for lo,hi in zip(bounds,bounds[1:]):
        chunk=OUT.parents[2]/'work'/f'poh-ch-{lo}.json'
        if chunk.exists():
            entries=json.loads(chunk.read_text())
        else:
            sql=f"""SELECT groupArray(tuple(tag,addr,b)) AS entries FROM (SELECT parts[1] AS tag, right(if(tag='{ADD}',parts[2],parts[3]),40) addr, min(block_number) b FROM (SELECT splitByChar(',',topics) parts,block_number FROM ethereum.logs PREWHERE block_number>={lo} AND block_number<{hi} AND address='{POH}') WHERE parts[1] IN ('{ADD}','{EVID}') GROUP BY tag,addr) FORMAT JSONEachRow"""
            for retry in range(4):
                p=subprocess.run(['curl','-sSL','--compressed','--max-time','90','--data-binary','@-','https://crypto-clickhouse.clickhouse.com/?user=crypto'],input=sql.encode(),capture_output=True)
                try:
                    entries=json.loads(p.stdout)['entries']
                    break
                except (KeyError,ValueError,TypeError):
                    if retry==3:raise RuntimeError((lo,p.stdout[:350],p.stdout[-350:]))
                    print('backoff',lo,p.stdout[:200],flush=True)
                    time.sleep(15*(retry+1))
            chunk.write_text(json.dumps(entries))
            time.sleep(2)
        for tag,addr,height in entries:
            key=(tag,addr)
            result[key]=min(int(height),result.get(key,int(height)))
        print('event IDs through',hi-1,len(result),flush=True)
    save('candidate-events.json.gz',[(tag,addr,h) for (tag,addr),h in result.items()])
if __name__=='__main__':census()
