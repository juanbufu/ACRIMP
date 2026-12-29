"""Plot only executable cells; do not turn an infeasible budget into zero cost."""
import csv
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
D=Path(__file__).resolve().parent
font=Path('/System/Library/Fonts/STHeiti Medium.ttc')
if font.exists():matplotlib.rcParams['font.family']=FontProperties(fname=font).get_name()
matplotlib.rcParams['axes.unicode_minus']=False
names={'proofcache':'ACRIMP','cmp-router':'缓存紧凑证明','miller-both-side':'强化 Miller','pickle-demand':'按需 PICKLE','jmt':'缓存 JMT','compact-deep':'局部选层','compact-leaf':'强简单叶','compact-frontier':'固定位置'}
with (D/'capacity-summary.csv').open() as f:rows=list(csv.DictReader(f))
fig,ax=plt.subplots(2,2,figsize=(12,8),layout='constrained',sharex=True)
sizes=[256,384,1024,4096]
for j,(ttl,title) in enumerate([(0,'只按容量淘汰'),(1,'每天另行清空')]):
    for i,(metric,divisor,label) in enumerate([('wire_B',1e6,'双向流量（MB）'),('total_cpu_s',1,'两端 CPU（秒）')]):
        a=ax[i,j]
        for k,(arm,name) in enumerate(names.items()):
            v={int(row['capacity_KiB']):float(row[metric])/divisor for row in rows if row['status']=='ok' and row['method']==arm and int(row['clear_days'])==ttl}
            a.plot([sizes.index(x) for x in sorted(v)],[v[x] for x in sorted(v)],color=plt.cm.tab10(k),marker=['o','s','^','D','v','+','x','|'][k],linestyle=['-','--','-.',':'][k%4],linewidth=1.5,label=name)
        a.set_title(title+' · '+label);a.set_xticks(range(4),['256 KiB','384 KiB','1 MiB','4 MiB'])
        a.set_ylim(bottom=0);a.grid(axis='y',alpha=.2)
fig.suptitle('30 天同一轨迹｜没有数据点表示冻结配置在该预算下不能运行，并非零成本')
handles,labels=ax[0,0].get_legend_handles_labels();fig.legend(handles,labels,loc='outside lower center',ncol=4)
fig.savefig(D/'capacity.png',dpi=150)
