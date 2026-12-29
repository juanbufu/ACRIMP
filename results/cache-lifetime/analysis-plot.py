"""Render four matched comparisons after analysis.py (.venv/bin/python)."""
import csv
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm
from matplotlib.font_manager import FontProperties
import numpy as np

d=Path(__file__).parent
font=Path('/System/Library/Fonts/STHeiti Medium.ttc')
if font.exists():
    matplotlib.rcParams['font.family']=FontProperties(fname=font).get_name()
matplotlib.rcParams['axes.unicode_minus']=False
with (d/'analysis-pairs.csv').open() as f:
    rows=list(csv.DictReader(f))
periods=[0,7,3,1]
labels=['不定时清空','每 7 天','每 3 天','每天']
fig,axes=plt.subplots(2,2,figsize=(13,8),layout='constrained')
methods=list(dict.fromkeys((r['ours'],r['baseline']) for r in rows))
ys=[('整套 vs ' if m.startswith('ProofCache') else '选层 vs ')+b for m,b in methods]
for i,(scope,unit,title) in enumerate([('all','saved_pct','全部查询：少传多少（%）'),('switch','saved_pct','换地址查询：少传多少（%）'),
                                        ('all','extra_cpu_s','整月：多用多少 CPU（秒）'),('switch','extra_cpu_s','换地址查询：多用多少 CPU（秒）')]):
    ax=axes.flat[i]
    values={(r['ours'],r['baseline'],int(r['period_days'])):float(r[unit]) for r in rows if r['scope']==scope}
    data=np.array([[values[m,b,p] for p in periods] for m,b in methods])
    # Shared color scale between the two scopes; values in cells are the actual estimate.
    scale=max(max(abs(float(r[unit])) for r in rows),.001)
    ax.imshow(data,cmap=('PiYG' if unit=='saved_pct' else 'PiYG_r'),norm=TwoSlopeNorm(0,-scale,scale),aspect='auto')
    for iy,vv in enumerate(data):
        for ix,v in enumerate(vv):
            ax.text(ix,iy,f'{v:+.2f}',ha='center',va='center',color='white' if abs(v)>scale*.64 else '#17221f',fontsize=11)
    ax.set_title(title,loc='left',fontsize=13); ax.set_xticks(range(4),labels);ax.set_yticks(range(len(ys)),ys)
    ax.tick_params(length=0); ax.spines[:].set_visible(False)
fig.suptitle('Farcaster 连续 30 天｜每个调用方 1 MiB｜绿色表示 ACRIMP 在该指标上较好',fontsize=14)
fig.savefig(d/'analysis-lifetime.png',dpi=170)
