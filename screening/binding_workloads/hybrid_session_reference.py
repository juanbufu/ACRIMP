"""After replay, compare the two fixed protocols separately for each USDC client."""

import argparse
import csv
import gzip
from collections import Counter, defaultdict
from pathlib import Path

from . import bench, roster_confirmation

OUT = roster_confirmation.OUT.parent / "hybrid-policy"


def reference():
    records = []
    for split in ("caller", "payer"):
        counts = defaultdict(Counter)
        with gzip.open(
            roster_confirmation.OUT / f"{split}-0-queries.csv.gz", "rt"
        ) as f:
            for row in csv.DictReader(f):
                session = counts[row["session"]]
                session[row["arm"]] += int(row["request_B"]) + int(row["reply_B"])
                if row["arm"] == "compact-deep":
                    session["queries"] += 1
        for name, vals in sorted(counts.items()):
            deep, full = vals["compact-deep"], vals["full-roster-delta"]
            records.append(
                {
                    "split": split,
                    "session": name,
                    "reads": vals["queries"],
                    "fixed_deep_B": deep,
                    "fixed_full_B": full,
                    "session_best_B": min(deep, full),
                    "cheaper": "deep"
                    if deep < full
                    else "full"
                    if full < deep
                    else "tie",
                }
            )
        selected = [r for r in records if r["split"] == split]
        with (roster_confirmation.OUT / "summary.csv").open() as f:
            old = next(r for r in csv.DictReader(f) if r["split"] == split)
        for col, key in (
            ("reads", "queries"),
            ("fixed_deep_B", "deep_B"),
            ("fixed_full_B", "roster_B"),
        ):
            assert sum(r[col] for r in selected) == int(old[key])
    bench.write_csv(OUT / "fixed-by-session.csv", records)
    return records


def figure(rows):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    payer = [r for r in rows if r["split"] == "payer"]
    with (OUT / "summary.csv").open() as f:
        results = {
            r["arm"]: int(r["bytes"])
            for r in csv.DictReader(f)
            if r["workload"] == "usdc-payer"
        }
    assert len(payer) == 137 and set(results) == {
        "rent",
        "count",
        "capacity",
        "compact-deep",
        "full-roster-delta",
    }
    font = (
        "Hiragino Sans GB"
        if Path("/System/Library/Fonts/Hiragino Sans GB.ttc").exists()
        else "Noto Sans CJK SC"
    )
    plt.rcParams.update(
        {
            "font.family": [font, "sans-serif"],
            "pdf.fonttype": 42,
            "font.size": 10,
            "axes.unicode_minus": False,
        }
    )
    ink, green, grey = "#203949", "#067a67", "#8499a7"
    fig, (ax, bx) = plt.subplots(1, 2, figsize=(11.8, 5.3))
    fig.subplots_adjust(left=0.08, right=0.96, bottom=0.24, top=0.74, wspace=0.53)
    fig.text(
        0.025, 0.916, "同一份 USDC 名单，137 个付款会话的选择", color=ink, fontsize=19
    )
    fig.text(
        0.025,
        0.842,
        "按付款人分别冷启动是部署敏感性实验。每个点代表一名付款人，每个会话最多保留 1 MiB。",
        color=ink,
    )
    ax.set_xscale("log")
    ax.axhline(1, color=ink, lw=1)
    for r in payer:
        y = r["fixed_deep_B"] / r["fixed_full_B"]
        ax.scatter(r["reads"], y, color=green if y > 1 else grey, s=20, alpha=0.66)
    ax.set_ylim(0, 2)
    ax.set_ylabel("固定局部证明流量 / 固定整表流量")
    ax.set_xlabel("该付款人的总查询数（对数刻度）")
    ax.set_title("事后回看两种固定动作", loc="left", color=ink, fontsize=12)
    ax.text(0.02, 0.94, "> 1：整表更省", transform=ax.transAxes, color=green, va="top")
    methods = {
        "compact-deep": "始终局部",
        "full-roster-delta": "始终整表",
        "capacity": "能装就同步",
        "count": "按次数购入",
        "rent": "按历史字节购入",
    }
    for y, (arm, label) in enumerate(methods.items()):
        x = results[arm] / 1e6
        bx.barh(y, x, height=0.48, color=green if arm == "rent" else grey)
        bx.annotate(
            f"{x:.3f}",
            (x, y),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            color=ink,
        )
    bx.set_yticks(range(len(methods)), methods.values())
    bx.invert_yaxis()
    bx.set_xlim(0, max(results.values()) / 1e6 * 1.18)
    bx.set_title("实际在线回放的双向流量", loc="left", color=ink, fontsize=12)
    bx.set_xlabel("全部付款会话合计（MB）")
    for a in (ax, bx):
        a.spines[:].set_visible(False)
        a.grid(axis="x", color="#dce4e7", linewidth=0.65)
        a.set_axisbelow(True)
        a.tick_params(length=0, pad=3)
    fig.text(
        0.025,
        0.075,
        "左图用完整会话判断哪种固定动作划算。右侧三条组合规则在运行时都看不到会话长度和未来更新。",
        color=ink,
    )
    for ext in ("png", "pdf"):
        fig.savefig(OUT / f"payer-routing.{ext}", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--plot", action="store_true")
    args = parser.parse_args()
    rows = reference()
    if args.plot:
        figure(rows)
