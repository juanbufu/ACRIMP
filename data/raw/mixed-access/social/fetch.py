from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess,json,gzip
from collections import Counter
HERE=Path(__file__).resolve().parent
BASE='https://optimism.blockscout.com/api?module=account&action=txlist&address=0x00000000fc6c5f01fc30151999387bb99a9f489b&startblock=111816000&endblock=112200000&offset=100&sort=asc&page='
def fetch(i):
 p=HERE/f'migrate-page-{i}.json.gz'
 if not p.exists():
  b=subprocess.check_output(['curl','-fsSL','--retry','3','--max-time','60',BASE+str(i)])
  if not isinstance(json.loads(b).get('result'),list): raise RuntimeError(b[:200])
  p.write_bytes(gzip.compress(b,compresslevel=3))
 rows=json.loads(gzip.decompress(p.read_bytes()))['result']
 print(i,len(rows),Counter((r['input'][:10],len(r['input']),r['isError']) for r in rows).most_common(8),flush=True)
if __name__ == '__main__':
 with ThreadPoolExecutor(4) as pool:
  list(pool.map(fetch,range(1,10)))
