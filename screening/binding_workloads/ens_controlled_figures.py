"""Plot the frozen ENS repeat-rate experiment from the complete raw run table."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

OUT = Path(__file__).resolve().parents[2] / "results/ens-controlled"
RATES = (0, 25, 50, 75, 100)
SEEDS = (101, 202, 303, 404, 505)
METHODS = {
    "proofcache": ("ACRIMP", "#176246", "o", "-"),
    "compact-router": ("紧凑多证明＋切换", "#276ba3", "s", "--"),
    "leaf-router": ("简单叶规则＋切换", "#ae571a", "^", "-."),
    "pickle-demand": ("PICKLE 按需移植", "#735d91", "D", ":"),
    "snapshot": ("固定快照", "#626b70", "v", "--"),
}
METRICS = {"bytes": "B", "total_ns": "ns"}


def aggregate(rows):
    samples = defaultdict(list)
    for row in rows:
        rate, seed, arm = int(row["rate_percent"]), int(row["seed"]), row["arm"]
        if rate not in RATES or seed not in SEEDS or arm not in METHODS:
            raise ValueError(f"unscheduled condition {(rate, seed, arm)}")
        if int(row["request_B"]) + int(row["reply_B"]) != int(row["bytes"]):
            raise ValueError("wire accounting differs from serialized request / reply")
        if not 0 < int(row["peak_B"]) <= 1 << 20:
            raise ValueError("cache cap violated")
        samples[rate, arm, seed].append(row)

    series = {}
    summary = []
    for rate in RATES:
        for arm in METHODS:
            by_seed = []
            for seed in SEEDS:
                run = samples[rate, arm, seed]
                if len(run) != 3 or len({r["rep"] for r in run}) != 3:
                    raise ValueError(f"missing/duplicate repetitions for {(rate, arm, seed)}")
                by_seed.append({k: median(int(r[k]) for r in run) for k in METRICS})
                if len({r["bytes"] for r in run}) != 1:
                    raise ValueError(f"non-reproducible traffic for {(rate, arm, seed)}")
            series[rate, arm] = by_seed
            record = {"rate_percent": rate, "arm": arm, "seeds": len(by_seed)}
            for field, unit in METRICS.items():
                vals = [s[field] for s in by_seed]
                if min(vals) <= 0:
                    raise ValueError(f"{field} should be positive")
                for stat, func in [("mean", mean), ("min", min), ("max", max)]:
                    record[f"{field}_{stat}_{unit}"] = func(vals)
            summary.append(record)

    gaps = []
    for rate in RATES:
        rivals = [r for r in summary if r["rate_percent"] == rate and r["arm"] != "proofcache"]
        best_bytes = min(r["bytes_mean_B"] for r in rivals)
        fastest = min(r["total_ns_mean_ns"] for r in rivals)
        winners = [r["arm"] for r in rivals if r["bytes_mean_B"] == best_bytes]
        fast = [r["arm"] for r in rivals if r["total_ns_mean_ns"] == fastest]
        for arm in winners:
            ours, rival = series[rate, "proofcache"], series[rate, arm]
            g = dict(rate_percent=rate, traffic_best_arm=arm, tied_traffic_best="|".join(winners),
                     fastest_rival="|".join(fast))
            for field, label, sign in [("bytes", "traffic_saved", -1), ("total_ns", "cpu_extra", 1)]:
                a, b = [r[field] for r in ours], [r[field] for r in rival]
                pct = [sign * 100 * (x-y)/y for x, y in zip(a,b)]
                g[f"{label}_pct"] = sign * 100 * (mean(a)-mean(b)) / mean(b)
                g[f"{label}_min_seed_pct"] = min(pct)
                g[f"{label}_max_seed_pct"] = max(pct)
                g[f"{label}_absolute_{METRICS[field]}"] = sign * (mean(a)-mean(b))
            gaps.append(g)
    return summary, gaps


def write_rows(path, rows):
    with path.open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def render(dest, summary, gaps):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager, pyplot as plt
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FuncFormatter, LogLocator
    font = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
    plt.rcParams.update({"font.family": ["DejaVu Sans", "Hiragino Sans GB" if font.exists() else "Noto Sans CJK SC"],
                         "font.size": 10, "pdf.fonttype": 42, "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False})
    fig, axes = plt.subplots(2, 2, figsize=(12, 8.4))
    fig.subplots_adjust(left=.085, right=.97, top=.758, bottom=.143, wspace=.28, hspace=.55)
    ink = "#193340"
    fig.text(.05,.954,"ENS 地址更新下，近期重查对流量和 CPU 的影响",size=20,color=ink)
    fig.text(.05,.899,"真实数据   5,838 次地址写入，保持链上顺序",size=12,color="#254f64")
    fig.text(.05,.857,"模拟查询   每条序列 512 次，8 个客户端，每个客户端 1 MiB 缓存",size=12,color="#69492c")
    legend = [Line2D([],[],color=c,marker=m,ls=ls,lw=2,label=name,markersize=5)
              for name,c,m,ls in METHODS.values()]
    fig.legend(handles=legend,loc="upper left",bbox_to_anchor=(.04,.839),ncol=5,frameon=False,columnspacing=1.8)
    for ax in axes.ravel():
        ax.set_axisbelow(True)
        ax.grid(axis="y",color="#dce3e5",lw=.7)
        ax.set_xlim(-6,106)
        ax.set_xticks(RATES, labels=[f"{r}%" for r in RATES])
        ax.tick_params(length=0,color="#86949a",pad=5)
        ax.spines[["left","bottom"]].set_color("#acb8ba")
    for ax, field, unit, scale, title in [
        (axes[0,0],"bytes","B",1024,"双向流量（KiB，对数轴）"),
        (axes[0,1],"total_ns","ns",1e9,"总进程 CPU（秒，对数轴）"),
    ]:
        for arm,(_,c,m,ls) in reversed(list(METHODS.items())):
            rows = sorted((r for r in summary if r["arm"] == arm),key=lambda r:r["rate_percent"])
            series = [[r[f"{field}_{stat}_{unit}"]/scale for r in rows] for stat in ("mean","min","max")]
            ax.fill_between(RATES,series[1],series[2],color=c,alpha=.08,lw=0)
            ax.plot(RATES,series[0],color=c,marker=m,ls=ls,ms=5,lw=2 if arm=="proofcache" else 1.6,
                    markerfacecolor="white" if arm!="proofcache" else c)
        ax.set_yscale("log")
        ax.yaxis.set_major_locator(LogLocator(base=10,subs=(1,2,5),numticks=10))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v,pos:f"{v:g}"))
        ax.tick_params(axis="y",which="minor",left=False,labelleft=False)
        ax.set_title(title,loc="left",pad=8,fontsize=12,color=ink)
    for ax, label, title in [
        (axes[1,0],"traffic_saved","ACRIMP 节省的流量（正值＝省流量）"),
        (axes[1,1],"cpu_extra","ACRIMP 增加的 CPU（正值＝多用 CPU）"),
    ]:
        ax.axhline(0,color="#35464e",lw=1)
        for row in gaps:
            rate, arm = row["rate_percent"],row["traffic_best_arm"]
            ties = row["tied_traffic_best"].split("|")
            x = rate + (ties.index(arm)-(len(ties)-1)/2)*1.7
            mid, lo, hi = (row[f"{label}_{s}"] for s in ("pct","min_seed_pct","max_seed_pct"))
            col,mark = METHODS[arm][1:3]
            ax.vlines(x,lo,hi,color=col,lw=1.3)
            ax.hlines([lo,hi],x-.65,x+.65,color=col,lw=1)
            ax.plot(x,mid,marker=mark,color=col,ms=6)
            if len(ties) == 1:
                ax.annotate(f"{mid:+.1f}%", (x, mid), xytext=(0, 9),
                            textcoords="offset points", ha="center", fontsize=8, color=ink,
                            bbox={"facecolor":"white", "edgecolor":"none", "pad":.3, "alpha":.9})
        ax.margins(y=.14)
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v,pos:f"{v:g}%"))
        ax.set_title(title,loc="left",pad=8,fontsize=12,color=ink)
        ax.set_xlabel("同一客户端重查近期名字的比例",labelpad=6)
    fig.text(.05,.065,"下排逐档与平均流量最小的对手比较。点形对应上方图例，同一对手用于比较 CPU。",size=10,color=ink)
    fig.text(.05,.028,"上排线为五个种子的均值，色带及下排竖线为种子最小至最大值。每个种子的 CPU 取三次运行中位数。",size=10,color=ink)
    dest.mkdir(exist_ok=True)
    for ext in ("png","pdf"):
        fig.savefig(dest/f"ens-cost.{ext}",dpi=190,facecolor="white")
    plt.close(fig)


    # The near-overlapping local methods need an exact-value view at print size.
    fig, axes = plt.subplots(1,2,figsize=(12,4.4))
    fig.subplots_adjust(left=.02,right=.99,top=.71,bottom=.20,wspace=.09)
    fig.text(.035,.91,"ENS 受控回放 · 各方法的平均成本",fontsize=18,color=ink)
    fig.text(.035,.80,"真实顺序：5,838 次 ENS 地址写入。模拟查询：512 次，8 个客户端，每个客户端 1 MiB。",fontsize=11,color=ink)
    for ax, metric, scale, title in [
        (axes[0], "bytes_mean_B", 1024, "每条序列的双向流量（KiB）"),
        (axes[1], "total_ns_mean_ns", 1e6, "每条序列的总进程 CPU（毫秒）"),
    ]:
        ax.axis("off")
        ax.set_title(title, loc="left", fontsize=12,color=ink)
        values = {(r["arm"],r["rate_percent"]): r[metric]/scale for r in summary}
        table = ax.table(cellText=[[name]+[f"{values[arm,r]:,.2f}" for r in RATES]
                                   for arm,(name,*_) in METHODS.items()],
                         colLabels=["重查比例"]+[f"{r}%" for r in RATES],
                         colWidths=[.30,.14,.14,.14,.14,.14], bbox=[0,0,1,1])
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        for (i,j), cell in table.get_celld().items():
            cell.set_linewidth(.5)
            cell.set_edgecolor("#dae2e4")
            cell.set_text_props(ha="left" if j==0 else "center", color=ink)
            cell.set_facecolor("#e7ecee" if i==0 else "#f0f5f3" if i==1 else "white")
    fig.text(.035,.08,"每列五个种子取均值，每个种子的 CPU 先取三次运行中位数。两张表均为数值越小越好。",size=10,color=ink)
    for ext in ("png","pdf"):
        fig.savefig(dest/f"ens-cost-table.{ext}",dpi=190,facecolor="white")
    plt.close(fig)


def main():
    with (OUT/"runs.csv").open() as src:
        summary,gaps = aggregate(csv.DictReader(src))
    write_rows(OUT/"method-summary.csv",summary)
    write_rows(OUT/"paired-gaps.csv",gaps)
    render(OUT/"figures",summary,gaps)


if __name__ == "__main__":
    main()
