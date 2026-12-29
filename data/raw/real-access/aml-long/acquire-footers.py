import urllib.request as u
from xml.etree import ElementTree as E
from pathlib import Path
import struct,concurrent.futures as cf,json,pyarrow.parquet as pq
out=Path('data/raw/real-access/aml-long');work=Path('work/real-access/aml-long')
def read_part(url,start,end):
 req=u.Request(url+'?piece='+str(start),headers={'Range':f'bytes={start}-{end}'})
 with u.urlopen(req,timeout=30) as f:
  assert f.status==206
  data=f.read()
 assert len(data)==end-start+1
 return data
def footer(p):
 date=p.stem[-10:]; obj=E.fromstring(p.read_bytes()).find('.//{*}Contents');sz=int(obj.findtext('{*}Size'));url='https://aws-public-blockchain.s3.us-east-2.amazonaws.com/'+obj.findtext('{*}Key')
 f=work/(date+'.pq')
 if not f.exists():
  last=read_part(url,sz-8,sz-1);assert last[-4:]==b'PAR1';k=struct.unpack('<I',last[:4])[0];part=read_part(url,sz-8-k,sz-9)
  with f.open('wb') as o:o.write(b'PAR1');o.seek(sz-8-k);o.write(part+last)
 pf=pq.ParquetFile(f);meta=pf.metadata;idx=pf.schema.names.index('block_number');groups=[meta.row_group(i).column(idx).statistics for i in range(meta.num_row_groups)]
 return dict(date=date,rows=meta.num_rows,objects=1,min_block=min(g.min for g in groups),max_block=max(g.max for g in groups),url=url)
with cf.ThreadPoolExecutor(10) as ex:r=list(ex.map(footer,sorted(out.glob('aws-*.xml'))))
(out/'metadata.json').write_text(json.dumps(r,indent=2));print(r,flush=True)
