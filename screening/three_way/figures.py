"""Matched comparisons on the frozen three-way ENS holdout."""
import csv
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from screening.binding_workloads.ens_controlled_figures import RATES, SEEDS, write_rows

OUT = Path(__file__).resolve().parents[2] / "results/three-way-holdout"
EXTERNAL = ("PICKLE", "Miller", "compact-cold")
FIXED = ("A", "B", "C")
ARMS = ("auto", *EXTERNAL, *FIXED, "A+C", "B+C")
LABEL = {
    "auto": "三路选择器（对照）",
    "PICKLE": "PICKLE 按需移植", "Miller": "Miller 机制移植", "compact-cold": "紧凑证明（每次重取）",
    "A": "A 固定紧凑（含缓存）", "B": "B 固定局部修补", "C": "C 快照优先（容量内）",
    "A+C": "紧凑或快照", "B+C": "修补或快照",
}
PUBLICATIONS = {
    "PICKLE": ("Kim 2026", "https://www.ndss-symposium.org/wp-content/uploads/futureg26-33.pdf"),
    "Miller": ("Miller et al. 2014", "https://doi.org/10.1145/2535838.2535851"),
    "compact-cold": ("Ramabaja and Avdullahu 2020", "https://arxiv.org/abs/2002.07648"),
}
SHORT = {"compact-cold": "紧凑重取", "A": "固定紧凑", "B": "固定修补", "C": "快照优先"}
TIMES = {"total_ms": "total_ns", "query_ms": "query_ns"}
COUNTS = ("a_n", "b_n", "c_n")
INK = "#1d3442"
COLORS = {"external": "#336582", "fixed": "#946036"}


def aggregate(rows):
    samples = defaultdict(dict)
    for row in rows:
        key = int(row["rate_percent"]), row["arm"], int(row["seed"])
        rate, arm, seed = key
        rep = int(row["rep"])
        if rate not in RATES or arm not in ARMS or seed not in SEEDS or rep in samples[key]:
            raise ValueError(f"unexpected or repeated condition {key}, repetition {rep}")
        if int(row["request_B"]) + int(row["reply_B"]) != int(row["bytes"]):
            raise ValueError(f"wire accounting mismatch {key}")
        if not 0 <= int(row["peak_B"]) <= 1 << 20:
            raise ValueError(f"cache budget exceeded {key}")
        samples[key][rep] = row
    summary, comparisons = [], []
    for rate in RATES:
        by_arm = {}
        for arm in ARMS:
            seeds = []
            for seed in SEEDS:
                sub = samples[rate, arm, seed]
                if set(sub) != {0, 1, 2}:
                    raise ValueError(f"missing cold repetitions in {(rate, arm, seed)}")
                record = {}
                for field in ("bytes", *COUNTS):
                    vals = {int(row[field]) for row in sub.values()}
                    if len(vals) != 1:
                        raise ValueError(f"{field} varies between identical replays")
                    record[field] = vals.pop()
                for target, field in TIMES.items():
                    record[target] = median(int(row[field]) for row in sub.values()) / 1e6
                if arm == "auto" and sum(record[k] for k in COUNTS) != int(sub[0]["queries"]):
                    raise ValueError("triage choices do not cover queries")
                seeds.append(record)
            by_arm[arm] = seeds
            paper, url = PUBLICATIONS.get(arm, ("", ""))
            summary.append(dict(rate_percent=rate, arm=arm, seeds=len(seeds),
                                literature_source=paper, literature_url=url,
                                **{k: mean(s[k] for s in seeds) for k in seeds[0]}))
        means = {arm: mean(x["bytes"] for x in by_arm[arm]) for arm in ARMS}
        ours = by_arm["auto"]
        for arm in ARMS[1:]:
            rival = by_arm[arm]
            family = EXTERNAL if arm in EXTERNAL else FIXED if arm in FIXED else ()
            kind = "external" if arm in EXTERNAL else "fixed" if arm in FIXED else "two-mode"
            row = dict(rate_percent=rate, comparator=arm, family=kind,
                       best_traffic=int(bool(family) and means[arm] == min(means[x] for x in family)))
            for field, label, sign in (("bytes", "traffic_saved", -1), ("total_ms", "cpu_extra", 1)):
                baseline = mean(x[field] for x in rival)
                value = mean(x[field] for x in ours)
                paired = [sign * (a[field]-b[field])/b[field]*100 for a, b in zip(ours, rival)]
                row.update({f"auto_{field}": value, f"comparator_{field}": baseline,
                            f"{label}_{field}": sign*(value-baseline),
                            f"{label}_pct": sign*(value-baseline)/baseline*100,
                            f"{label}_seed_min_pct": min(paired), f"{label}_seed_max_pct": max(paired)})
            comparisons.append(row)
    return summary, comparisons


def render(dest, summary, comparisons):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager, pyplot as plt
    from matplotlib.ticker import FuncFormatter, MaxNLocator

    font = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
    plt.rcParams.update({"font.family": ["DejaVu Sans", "Hiragino Sans GB" if font.exists() else "Noto Sans CJK SC"],
                         "font.size": 11, "pdf.fonttype": 42, "axes.unicode_minus": False,
                         "axes.spines.top": False, "axes.spines.right": False})
    dest.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 2, figsize=(13.2, 9.0))
    fig.subplots_adjust(left=.083, right=.978, top=.715, bottom=.158, wspace=.21, hspace=.59)
    fig.text(.05, .959, "三路选择器在新 ENS 窗口的流量与 CPU", fontsize=21, color=INK)
    fig.text(.05, .908, "真实记录按链上顺序更新 .eth 名字的登记到期时间。查询由程序生成，横轴控制每位客户端回查近期名字的比例。", color=INK)
    fig.text(.05, .867, "每条序列 512 次查询，8 位客户端，各有 1 MiB 缓存。每一档都选同组流量最小的对手，再与这位对手比 CPU。", color=INK)
    for pair, family, heading, y in zip(axes, ("external", "fixed"),
            ("与论文机制的同条件移植比较", "与固定用一种方法比较"), (.803, .424)):
        winners = [r for r in comparisons if r["family"] == family and r["best_traffic"]]
        fig.text(.05, y, heading, fontsize=15, color=COLORS[family])
        for ax, label, title in zip(pair, ("traffic_saved", "cpu_extra"),
                ("双向流量节省（越高越好）", "总 CPU 增量（越低越好）")):
            ax.axhline(0, color="#85959a", lw=1)
            markers = []
            for rate in RATES:
                selected = [row for row in winners if row["rate_percent"] == rate]
                markers.append(f"{rate}%\n" + "/".join(SHORT.get(r["comparator"], r["comparator"]) for r in selected))
                for ix, row in enumerate(selected):
                    x = rate + (ix-(len(selected)-1)/2)*2.8
                    mid, lo, hi = [row[f"{label}_{tail}"] for tail in ("pct", "seed_min_pct", "seed_max_pct")]
                    c = COLORS[family]
                    ax.vlines(x, lo, hi, color=c, lw=1.3)
                    ax.hlines([lo, hi], x-.7, x+.7, color=c, lw=1)
                    ax.plot(x, mid, "o", ms=5, color=c)
                    if len(selected) == 1:
                        ax.annotate(f"{mid:+.2f}%", (x, mid), xytext=(0, 8), textcoords="offset points",
                                    ha="center", fontsize=8.5, color=INK,
                                    bbox=dict(facecolor="white", edgecolor="none", alpha=.85, pad=.3))
            ax.set_title(title, loc="left", fontsize=12, color=INK)
            ax.set_xlim(-9, 109)
            ax.set_xticks(RATES, markers, fontsize=9)
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, pos: f"{v:g}%"))
            ax.yaxis.set_major_locator(MaxNLocator(5))
            ax.grid(axis="y", color="#e4e9eb", lw=.6)
            ax.spines[["left", "bottom"]].set_color("#b0babe")
            ax.tick_params(length=0, pad=5)
            ax.margins(y=.27)
    fig.text(.05, .065, "点为五个种子的均值之比，竖线为各配对种子差异的范围。每个种子的 CPU 取三次冷启动中位数，包括建树、更新、选择和验证。", color=INK, size=10)
    fig.text(.05, .028, "上排采用 PICKLE（Kim，2026）、Miller 等（2014）和紧凑证明（Ramabaja 与 Avdullahu，2020）的机制。下排 A 包含跨查询缓存。", color=INK, size=10)
    for ext in ("png", "pdf"):
        fig.savefig(dest/f"comparison.{ext}", dpi=170, facecolor="white")
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(13.2, 6.0))
    fig.subplots_adjust(left=.035, right=.98, top=.72, bottom=.17, wspace=.10)
    fig.text(.035, .93, "每条序列实际传了多少，计算用了多久", fontsize=20, color=INK)
    fig.text(.035, .854, "真实 .eth 登记到期时间更新，搭配 512 次模拟查询。列头是同一客户端重查近期名字的比例。两表数值越低越好。", size=11, color=INK)
    values = {(r["arm"], r["rate_percent"]): r for r in summary}
    for ax, field, scale, title in zip(axes, ("bytes", "total_ms"), (1024, 1), ("双向流量（KiB）", "总 CPU（毫秒）")):
        ax.axis("off")
        ax.set_title(title, loc="left", fontsize=13, color=INK)
        cells = [[LABEL[arm]] + [f"{values[arm,rate][field]/scale:,.2f}" for rate in RATES] for arm in ARMS]
        table = ax.table(cellText=cells, colLabels=["方法"] + [f"{r}%" for r in RATES], bbox=[0, 0, 1, 1],
                         colWidths=[.33, .134, .134, .134, .134, .134])
        table.auto_set_font_size(False)
        table.set_fontsize(9)
        for (i,j), cell in table.get_celld().items():
            cell.set_linewidth(.55)
            cell.set_edgecolor("#d9e0e2")
            cell.set_text_props(ha="left" if not j else "center", color=INK)
            cell.set_facecolor("#e6ecee" if i==0 else "#e8f4ef" if i==1 else "#f4f8fa" if 2<=i<=4 else "white")
    fig.text(.035, .077, "浅蓝三行为论文机制的同条件移植。A、B、C 为单策略对照，末两行为只开放两种动作的内部对照。", size=10, color=INK)
    fig.text(.035, .029, "每个数是五个种子的平均值，每种子的 CPU 先取三次中位数。被验证的是投影表公布的最新到期时间。", size=10, color=INK)
    for ext in ("png", "pdf"):
        fig.savefig(dest/f"all-methods.{ext}", dpi=170, facecolor="white")
    plt.close(fig)


def main():
    with (OUT / "runs.csv").open() as src:
        summary, comparisons = aggregate(csv.DictReader(src))
    write_rows(OUT / "method-summary.csv", summary)
    write_rows(OUT / "paired-gaps.csv", comparisons)
    render(OUT / "figures", summary, comparisons)


if __name__ == "__main__":
    main()
