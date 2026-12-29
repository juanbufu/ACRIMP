"""Generate Chinese report and tablet-readable figure from measured observations."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
D=Path(__file__).resolve().parent
def load(file):
    with (D/file).open() as f:return list(csv.DictReader(f))
s=load('network-summary.csv'); p=load('network-paired.csv'); c=load('network-calibration.csv')
order=['loopback','1Mbps-4ms','10Mbps-4ms','10Mbps-30ms']
arms={'proofcache':'ACRIMP','cmp-router':'带缓存紧凑证明','miller-both-side':'强化 Miller','pickle-demand':'按需 PICKLE','jmt':'JMT＋缓存','compact-deep':'内层选层','compact-leaf':'强简单叶','compact-frontier':'固定位置'}
def by(rows,arm,period,link):
    return next(r for r in rows if r.get('arm',r.get('baseline'))==arm and int(r['period_days'])==period and r['link']==link)
fig,axs=plt.subplots(1,2,figsize=(13,5.8),layout='constrained')
for ax,t,title in zip(axs,[0,1],['Capacity eviction only','Additional daily clear']):
    for arm,color,m in [('cmp-router','#194e74','o'),('miller-both-side','#3d895f','s'),('pickle-demand','#b56031','v'),('jmt','#6549a6','D')]:
        rs=[by(p,arm,t,l) for l in order]
        vals=[float(r['ours_minus_baseline_ms']) for r in rs]
        lo=[v-float(r['min_ms']) for v,r in zip(vals,rs)]
        hi=[float(r['max_ms'])-v for v,r in zip(vals,rs)]
        ax.errorbar(range(4),vals,yerr=[lo,hi],color=color,marker=m,linestyle='--',linewidth=1,capsize=3,label={'cmp-router':'Cached compact','miller-both-side':'Miller port','pickle-demand':'PICKLE port','jmt':'Cached native JMT'}[arm])
    ax.axhline(0,color='#555',linewidth=.8);ax.set_xticks(range(4),['Loopback','1 Mbps\n4 ms','10 Mbps\n4 ms','10 Mbps\n30 ms'])
    ax.set_title(title);ax.set_ylabel('ACRIMP minus comparator (ms / query)');ax.grid(axis='y',alpha=.2)
fig.suptitle('Transport only: measured mean difference (median and range of three rounds)',fontsize=14)
fig.legend(*axs[0].get_legend_handles_labels(),loc='outside lower center',ncol=4)
fig.savefig(D/'network-latency.png',dpi=150)
txt=['# 带宽和往返时间：八种方法在同一组真实查询上实发多少时间','',
'从整月 66,513 次已核验查询中按序号分层随机抽 64 笔。两种清空设置、八种方法、四条可控链路、三轮共 12,288 次业务 TCP 往返，另有 96 次校准。取自真实验证报文的请求/响应长度，传输内容为等长填充字节。没有在网络阶段重新计算证明；所以这些是传输耗时，不是完整服务响应时间。四种网络条件是实验设置，并非 Farcaster 用户实际使用的网络。','',
'![三轮配对均值与范围；负值表示 ACRIMP 的运输时间较短](network-latency.png)','',
'每行是同一轮、相同查询位置的平均往返时间相减，再取三轮中位数。下表为完整 ACRIMP 减对手（毫秒）；负数为较快。格内斜线左为仅容量淘汰，右为每天清空。','',
'| 对手 | 无整形回环 | 1 Mbit/s、4 ms | 10 Mbit/s、4 ms | 10 Mbit/s、30 ms |','|---|---:|---:|---:|---:|']
for arm,name in list(arms.items())[1:]: txt.append('| '+name+' | '+' | '.join(' / '.join(f"{float(by(p,arm,t,l)['ours_minus_baseline_ms']):+.3f}" for t in [0,1]) for l in order)+' |')
txt+=['','**与 CPU 分开看网络效应。** 固定 4 ms 传播延迟时，从 1 提到 10 Mbit/s，传同一批字节变快了；网络快慢不会改变验证协议要传的认证字节。独立提高传播延迟时，每个方法都必须完成同一次往返，平均耗时随之升高。','']
for t,name in [(0,'只按容量淘汰'),(1,'每天清空')]:
    r=by(p,'jmt',t,'1Mbps-4ms'); compact=by(p,'cmp-router',t,'1Mbps-4ms')
    txt.append(f"在 1 Mbit/s、4 ms、{name}时，ACRIMP 相对带缓存 JMT 的三轮均值差范围是 {float(r['min_ms']):+.3f} 至 {float(r['max_ms']):+.3f} ms；相对带缓存紧凑证明是 {float(compact['min_ms']):+.3f} 至 {float(compact['max_ms']):+.3f} ms。")
txt+=['','固定位置与按需 PICKLE 在同样位置发送等长报文，但不同时刻实测，二者的差异展示了底层计时波动。TCP 时间差很小时，以[三轮范围](network-paired.csv)判断方向是否反复，不宣称所有方法都明显加速。运行在单机用户态限速通道，调度、计时粒度与共用硬件负载均计入；不外推生产 p95。','',
'| 校准：1 B 请求 / 回复长度 | 无整形回环 | 1 Mbit/s、4 ms | 10 Mbit/s、4 ms | 10 Mbit/s、30 ms |','|---|---:|---:|---:|---:|']
for b in [1,4096]:txt.append(f'| {b} B 回复 | '+' | '.join(f"{float(next(r for r in c if r['link']==l and int(r['reply_B'])==b)['median_ms']):.3f} ms" for l in order)+' |')
txt+=['','[实验计划](network-protocol.md) · [单项均值及样本 p95](network-summary.csv) · [逐笔计时](network-observations.csv) · [全月流量与两端 CPU](../cache-lifetime/analysis-pairs.csv)。从仓库根运行 `python3 results/system-factors/network-run.py`，用含 matplotlib 的 Python 运行 `results/system-factors/network-report.py` 重建本页和图。']
(D/'network-results.zh-CN.md').write_text('\n'.join(txt)+'\n')
