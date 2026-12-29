"""Publish the measured comparison, not projected results: run analysis.py first."""
import csv
from pathlib import Path
D=Path(__file__).parent
def read(name):
    with (D/name).open() as f: return list(csv.DictReader(f))
rs=read('analysis-pairs.csv'); ab=read('analysis-comparison.csv'); weeks=read('analysis-weeks.csv');age=read('reuse-age.csv')
periods=[0,7,3,1]
tags={0:'只按容量淘汰',7:'每 7 天清空',3:'每 3 天清空',1:'每天清空'}
ours='ProofCache 完整系统'; inner='选层（内层）'
comp=list(dict.fromkeys((r['ours'],r['baseline']) for r in rs))
ix={(r['ours'],r['baseline'],int(r['period_days']),r['scope']):r for r in rs}
ax={(r['method'],int(r['period_days']),r['scope']):r for r in ab}
def signed(v): return f'{float(v):+.2f}'
def cell(m,b,t,key): return ' / '.join(signed(ix[m,b,t,g][key]) for g in ['all','switch'])
def table(header,body):
    return '\n'.join('| '+' | '.join(row)+' |' for row in [header,['---']*len(header),*body])
def baseline_table(key):
    return table(['比较',*[tags[t] for t in periods]],[
        [('整套 vs ' if m==ours else '内层选层 vs ')+b,*[cell(m,b,t,key) for t in periods]] for m,b in comp])
def ba(p,g,k): return float(ax[ours,p,g][k])
def common_resets():
    return table(['清缓存规则','整窗双向流量（B）','换地址流量（B）','整窗 CPU（秒）','换地址 CPU（秒）'],[
        [tags[p],f'{int(ba(p,"all","traffic_B")):,}',f'{int(ba(p,"switch","traffic_B")):,}',f'{ba(p,"all","cpu_s"):.3f}',f'{ba(p,"switch","cpu_s"):.3f}'] for p in periods])
def wk(m,b):
    data=[float(r['saved_pct']) for r in weeks if r['scope']=='all' and r['ours']==m and r['baseline']==b and int(r['to_day'])-int(r['from_day'])==6]
    assert len(data)==16
    return f'{min(data):+.2f}% 至 {max(data):+.2f}%（{sum(x>0 for x in data)}/16 为正）'
lines=['# 缓存清空周期对流量与 CPU 的影响','',
'四种设置下，ACRIMP 完整实现的整月流量都低于本次四个外部对照。最接近的是带缓存紧凑证明：只按容量淘汰时省 3.07%，每天清空时省 2.25%；在换地址查询上分别省 4.33% 和 3.34%。每天清空缩小了这个优势，没有抹去它。分周有反例，CPU 也没有普遍优势。','',
'Farcaster 连续 30 天、11 个直接调用方、66,513 次完整请求。换地址的 35,654 次属于整窗内的一部分。每个方法都从空缓存起步；客户端预算均为 1 MiB。清除的是两端关于会话和证明的记忆，服务端的真实目录继续处理更新。每 7/3/1 天分别经历 4/9/29 次清空。数据是真实链上执行，清空规则是人为实验条件。','',
'![流量和 CPU 的四组匹配比较](analysis-lifetime.png)','',
'## ACRIMP 完整实现的实际用量','',common_resets(),'',
f'相对于不定时清空，每天清空后，整套系统在相同查询上多传 {int(ba(1,"all","traffic_B")-ba(0,"all","traffic_B")):,} 字节（{(ba(1,"all","traffic_B")/ba(0,"all","traffic_B")-1)*100:+.2f}%）。下面的表换一个分母：在**同一种清空方式下**与别的方法比较。','',
'## 与已有机制及简单规则相比','',
'每格均为 **整窗 / 换地址**。上四行用完整系统比外部机制；下两行在同一认证树、缓存和编码器中只换决定补发位置的规则。所有百分比先把各自范围内的字节加总，再除以相同范围下对手的总字节。','',
'**少传的双向字节比例（%）**。正数说明我们流量更小。','',baseline_table('saved_pct'),'',
'**多用的两端 CPU（秒）**。正数说明我们耗时更多。每轮按相同序号相减，取三轮中位数；不是实际联网耗时。','',baseline_table('extra_cpu_s'),'',
'整月 CPU 计建树、建立/清除会话、写更新、生成答复和验根。换地址列是该组请求的处理 CPU；Python 实现单列会话维护，JMT 原生 Rust 将会话维护计入触发请求。因此 JMT 子集 CPU 与 Python 口径略有不同。不同实现和同时运行的作业也影响 CPU；原始轮次和差值范围已提供，不能据此把细小 CPU 差距写成稳定加速。','',
'## 为什么清一次缓存不等于整天没缓存','',
'同一调用方换地址时，35,343 / 35,654 次距它上一次请求不足一小时（99.13%）。即使每天清空，也只让 120 次换地址查询成为该调用方在新周期中的第一笔。此后仍能使用本周期新留下的材料。这个数字描述**请求间隔**，不代表每次都能够复用证明，清空的影响也可以延续多笔。','']
non,=[r for r in age if int(r['reset_days'])==0]
total=sum(int(non[k]) for k in ('under_1min','1min_to_1h','1h_to_1d','at_least_1d'))
lines += [f'真正核实复用了多久，要看节点本身。不定时清空时，{non["selections"]} 个被选中发送的内部节点中，有 {total} 个在变更前直接用于后续查询；其中 {total-int(non["at_least_1d"])} 个不到一天就用上，{non["at_least_1d"]} 个至少隔了一天。没有观察到直接复用的节点也全部计入了流量。[复用年龄明细](reuse-age.csv)。','',
'## 分周看是否重复出现','',
'从窗口起点连续分成 4 个整周，再余 2 天。缓存沿真实轨迹连续运行，不因分析切周而清空。下表统计每周 × 4 种清空设置（16 个非独立观察格）的整窗节流范围；最后 2 天仍计入整月主表，另列在明细。不要把短窗口的起伏归因于时间本身。','',
table(['比较','16 个周 × 设置中的整窗节流范围'],[[('整套 vs ' if m==ours else '内层选层 vs ')+b,wk(m,b)] for m,b in comp]),'',
'明显的反例发生在每天清空时：第二个完整周比带缓存紧凑证明多传 4,956 字节（0.50%），第三个完整周多传 4,910 字节（0.45%）。它们都计入了整月结果。四档整月胜出，不等于每一周或每一个调用方都胜出。','',
'这一实验针对单个 30 天历史窗口和同步整会话清空；未实测逐节点 TTL、设备系统自动回收、失去缓存后重新协商的网络往返，以及用户手机的真实 CPU。','',
'[运行方案](protocol.zh-CN.md) · [所有方法的绝对量](analysis-comparison.csv) · [逐对字节、CPU 与差值范围](analysis-pairs.csv) · [分周结果](analysis-weeks.csv) · [请求回访间隔](analysis-return-gaps.csv) · [每周期冷启动次数](analysis-cold-starts.csv)']
(D/'analysis-results.zh-CN.md').write_text('\n'.join(lines)+'\n')
