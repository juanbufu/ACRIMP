"""Plot measured packet counts and modeled network cost; no WAN claims."""
import csv
from pathlib import Path
import statistics

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np


def main():
    root=Path(__file__).resolve().parents[1]/'results/eager-adaptive-repair'
    out=root/'figures';out.mkdir(exist_ok=True)
    grid=list(csv.DictReader((root/'network-sensitivity.csv').open()))
    bandwidths=sorted({int(x['bandwidth_mbps']) for x in grid})
    rtts=sorted({int(x['rtt_ms']) for x in grid})
    cells=np.array([[next(float(x['latency_saving_pct']) for x in grid
                        if int(x['bandwidth_mbps'])==b and int(x['rtt_ms'])==r)
                     for r in rtts] for b in bandwidths])
    fig,ax=plt.subplots(figsize=(9,3.7),layout='constrained')
    limit=max(1.5,float(np.abs(cells).max()))
    im=ax.imshow(cells,cmap='RdYlGn',vmin=-limit,vmax=limit,aspect='auto')
    for i in range(len(bandwidths)):
        for j in range(len(rtts)):
            ax.text(j,i,f'{cells[i,j]:+.2f}%',ha='center',va='center',fontsize=12)
    ax.set(xticks=range(len(rtts)),xticklabels=rtts,yticks=range(len(bandwidths)),
           yticklabels=bandwidths,xlabel='Round-trip latency (ms)',ylabel='Bandwidth (Mbps)',
           title='Where does adaptive repair help?')
    fig.colorbar(im,ax=ax,label='Modeled end-to-end time reduction (%)')
    fig.supxlabel('Development sensitivity, not an independent test. Real packets and CPU; modeled network.\n'
                  'Fixed candidate parameters; best of 88 fixed-cut / fixed-fanout configurations per cell.',fontsize=9)
    fig.savefig(out/'network-window.png',dpi=180);fig.savefig(out/'network-window.svg');plt.close(fig)

    rows=[r for r in csv.DictReader((root/'confirmation-summary.csv').open())
          if r['comparator_label']=='confirmation_oracle_diagnostic']
    networks=list(dict.fromkeys(r['network'] for r in rows))
    fig,axes=plt.subplots(1,3,figsize=(12,4.5),layout='constrained')
    metrics=[('latency_saving_pct','End-to-end time'),('byte_saving_pct','Total transferred bytes'),
             ('extra_network_saving_pct','Extra verification + repair network cost')]
    colors=['#245a83','#41a49b']
    for ax,(key,title) in zip(axes,metrics):
        for i,net in enumerate(networks):
            vals=[float(r[key]) for r in rows if r['network']==net]
            median=statistics.median(vals)
            ax.bar(i,median,color=colors[i%len(colors)],width=.55,alpha=.7)
            ax.scatter([i]*len(vals),vals,color='black',s=22,zorder=3)
            ax.annotate(f'{median:+.2f}%',(i,median),xytext=(0,7 if median>=0 else -17),
                        textcoords='offset points',ha='center',fontsize=11)
        ax.axhline(0,color='#777',lw=.8)
        ax.set_xticks(range(len(networks)),[n.replace('-',' /\n') for n in networks],fontsize=10)
        ax.set_title(title,fontsize=11);ax.set_ylabel('Reduction (%)');ax.margins(y=.3)
    fig.suptitle('Independent confirmation: benefits and trade-offs',fontsize=15)
    fig.supxlabel('32,768 new Hop records; three fault-position seeds; 33 altered records per run.\n'
                  'Dots: each seed. Bars: median. Best of 88 fixed-cut / fixed-fanout configurations.\n'
                  'Extra network cost includes the initial directory. All times use a network model.',fontsize=9)
    fig.savefig(out/'confirmation.png',dpi=180);fig.savefig(out/'confirmation.svg');plt.close(fig)


if __name__=='__main__':
    main()
