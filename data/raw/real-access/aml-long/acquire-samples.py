from pathlib import Path
import importlib.util, concurrent.futures as cf,json,re,gzip
p=Path('data/raw/real-access/aml-events/fetch.py')
s=importlib.util.spec_from_file_location('aml_fetch_rpc',p);mod=importlib.util.module_from_spec(s);s.loader.exec_module(mod)
import sys
base=int(sys.argv[1])
def part(lo):
 used=set();hi=lo+9
 a,b=[sorted(map(mod.content,mod.logs(ep,lo,hi,used))) for ep in mod.ENDPOINTS]
 assert a==b
 rows=[(block,pos,bh,tx,contract,topics,value) for block,pos,bh,tx,ti,contract,topics,value in a if len(topics)==3 and all(re.fullmatch('0x0{24}[a-f0-9]{40}',t) for t in topics[1:]) and re.fullmatch('0x[a-f0-9]{64}',value)]
 out=Path('data/raw/real-access/aml-long'); (out/f'sample-{lo}.json.gz').write_bytes(gzip.compress(json.dumps(rows,separators=(',',':')).encode(),compresslevel=1,mtime=0))
 return len(rows),sorted(used)
with cf.ThreadPoolExecutor(4)as ex: print(list(ex.map(part,range(base,base+(60 if base==26280000 else 100),10))),flush=True)
