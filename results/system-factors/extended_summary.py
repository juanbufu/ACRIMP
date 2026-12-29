"""Check full monthly runs and compile absolute and paired against like for like."""
import csv
import gzip
import hashlib
import json
from pathlib import Path
from statistics import median
from extended import ARMS
D=Path(__file__).resolve().parent; E=D/'extended-ledgers'; L=D.parent/'cache-lifetime/outputs'
def read(folder,a,t,r):
    return json.loads((folder/f'{a}-{t}d-r{r}.json').read_text())
def val(s,g):
    a=s['stats'][g];return a['request_B']+a['reply_B'],(s['total_ns'] if g=='all' else a['query_ns'])/1e9
rows=[]
names={'compact-depth1':'最多补一层','compact-depth2':'最多补两层','fixed':'V²FS 页移植：固定页','sparse-wire':'V²FS 页移植：线上去填充','compact-cache':'V²FS 页移植：传输/缓存去填充','fresh-points':'无历史点证明','cached-points':'带缓存点证明','capacity':'能装下就同步','count':'按次数切换'}
for t in (0,1):
    for a in ARMS:
        ours='compact-deep' if a.startswith('compact-depth') else 'proofcache'
        baseline=[read(E,a,t,r) for r in range(3)]
        system=[read(L,ours,t,r) for r in range(3)]
        assert all(x['writes']==15290 and x['peak_B']<=2**20 and x['purges']==29*t for x in baseline)
        assert len({s['roots_answers_sha256'] for s in baseline+system})==len({s['wire_sha256'] for s in baseline})==1
        with gzip.open(E/f'{a}-{t}d-queries.csv.gz','rt') as f:
            sig=hashlib.sha256();n=0
            for n,row in enumerate(csv.DictReader(f),1):
                sig.update(int(row['request_B']).to_bytes(4,'big')+int(row['reply_B']).to_bytes(4,'big'))
            assert n==66513 and sig.hexdigest()==baseline[0]['wire_sha256']
        for g in ('all','switch'):
            ob=val(system[0],g)[0]; bb=val(baseline[0],g)[0]
            assert bb>0 and len({val(x,g)[0] for x in baseline})==1
            bc=[val(x,g)[1] for x in baseline]; oc=[val(x,g)[1] for x in system]
            # CPU rounds from separate campaigns; no simultaneous pairing implied.
            rows.append(dict(period_days=t,scope=g,baseline=a,ours=ours,baseline_B=bb,ours_B=ob,saved_pct=100*(1-ob/bb),
                             baseline_cpu_s=median(bc),ours_cpu_s=median(oc),difference_of_medians_s=median(oc)-median(bc)))
with (D/'extended-comparison.csv').open('w',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
s=['# 同一月度轨迹上的扩展对照','',
   '每笔验根、逐轮校对报文长度指纹。九个工程对照各跑两种清空制度、三轮，共 54 次。前两行仅比选层规则（关闭外层开关）；其余和完整系统比。以下为整窗，以该行对手为分母，正数表示我们少传。CPU 为三轮进程时间中位数；两轮实验批次不同，差额不解释为同机同时配对。','',
   '| 对手 | 只按容量淘汰：少传 | 每天清空：少传 | 每天清空：对手 / 我方整窗 CPU（秒） |','|---|---:|---:|---:|']
for a in ARMS:
    u,v=[x for x in rows if x['scope']=='all' and x['baseline']==a]
    s.append(f"|{names[a]}|{u['saved_pct']:+.2f}%|{v['saved_pct']:+.2f}%|{v['baseline_cpu_s']:.2f} / {v['ours_cpu_s']:.2f}|")
s+=['','容量/次数切换仍使用同一增量证明构造组件，整表在 1 MiB 内装不下；它们不是独立前作。V²FS 三行也只是同一家机制的不同移植。该表不重复计入独立胜场。[全部字节、CPU 和换址数据](extended-comparison.csv) · [逐笔和逐轮账本](extended-ledgers/)']
(D/'extended.zh-CN.md').write_text('\n'.join(s)+'\n')
