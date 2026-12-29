"""Compare sums in matched groups and scopes; do not average query percentages."""
import csv
from pathlib import Path
D=Path(__file__).resolve().parent
with (D/'activity.csv').open() as f:
    data={(int(r['clear_days']),r['arm'],r['scope'],r['writes_since_previous_query']):(int(r['queries']),int(r['traffic_B'])) for r in csv.DictReader(f)}
s=['# 更新间隔与换地址：什么时候更省，什么时候反而多传？','',
   '这是既有 30 天真实轨迹的分组，不是模拟插入的更新。写入组按全局登记表计数，含暂态和回滚；它不表示所查地址发生了多少次变化。所有 66,513 个查询先按原顺序执行。下表取其中 35,654 个前后换地址的请求，以带缓存紧凑证明为分母，对比完整系统。正数表示省，负数表示多传。','',
   '|距该调用方上次查询经历的写组|换址笔数|只按容量淘汰|每 7 天清空|每 3 天清空|每天清空|','|---|---:|---:|---:|---:|---:|']
for k in ('0','1','2-9','10+'):
    vals=[]
    for t in (0,7,3,1):
        n,b=data[t,'cmp-router','switch',k]
        _,ours=data[t,'proofcache','switch',k]
        vals.append(f'{100*(b-ours)/b:+.2f}%')
    s.append(f'|{k}|{n:,}|'+ '|'.join(vals)+'|')
s+=['','写组多的两组样本少，且可能来自不同调用者或访问不同树枝；不能把分组差异解释成写入次数单独造成。完整应用流量（含其余调用方与不换址请求）另列在[八方法、四档周期原表](activity.csv)。']
(D/'activity.zh-CN.md').write_text('\n'.join(s)+'\n')
