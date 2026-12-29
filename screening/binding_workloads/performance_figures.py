"""Render measured holdout traffic, computation and transport from the raw summaries."""

import csv
import gzip
from collections import defaultdict
from pathlib import Path
from statistics import median

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.ticker import FixedLocator, ScalarFormatter

from . import bench
from .network_projection import OUT, PREVIOUS

METHODS = {
    "compact-deep": "自适应修补",
    "compact-leaf": "只在能修到叶时深入",
    "journal-frontier-4": "增量更新（最多四片）",
    "compact-whole": "整目录差分",
    "pickle-demand": "PICKLE 远端按需移植",
    "compact-depth4": "最多下探四层",
    "compact-frontier": "直接补原位置",
    "v2fs-page-port": "V²FS 页路径移植",
    "cached-points": "带缓存的点证明",
    "fresh-points": "每次重新给点证明",
    "pytrie-mpt": "Ethereum MPT（另一种根）",
}
GREEN, INK, MUTED = "#007565", "#19334b", "#56697a"


def read(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def combined():
    timing = {
        (r["arm"], r["metric"]): r
        for r in read(OUT / "timing-summary.csv")
        if r["window"] == "new72h"
    }
    counts = {}
    for r in read(PREVIOUS / "summary.csv"):
        if r["window"] == "new72h":
            arm = r["arm"]
            wall = timing[arm, "wall_ns"]
            counts[arm] = {
                "bytes": int(r["bytes"]),
                "online_us": float(timing[arm, "online_cpu_ns"]["mean"]) / 1000,
                "local_p95_us": float(wall["p95"]) / 1000,
                "rounds": 1.0,
                "peak_B": int(r["client_peak_B"]),
            }
    for arm, values in counts.items():
        values["batch"] = "seven"
    times = defaultdict(list)
    for rep in range(3):
        native = {
            (r["arm"], r["metric"]): r
            for r in read(OUT / f"timing-new72h-{rep}-quantiles.csv")
        }
        for arm in counts:
            times[arm].append(
                (
                    float(native[arm, "online_cpu_ns"]["total"])
                    / float(native["compact-deep", "online_cpu_ns"]["total"]),
                    float(native[arm, "wall_ns"]["p95"])
                    / float(native["compact-deep", "wall_ns"]["p95"]),
                )
            )

    external = defaultdict(list)
    for rep in range(3):
        table = read(OUT / f"external-paired-{rep}.csv")
        elapsed = defaultdict(list)
        with gzip.open(OUT / f"external-paired-{rep}-queries.csv.gz", "rt") as stream:
            for q in csv.DictReader(stream):
                elapsed[q["arm"]].append(int(q["wall_ns"]))
        stats = {}
        for row in table:
            arm = row["arm"]
            n = int(row["calls"])
            assert len(elapsed[arm]) == n == 60634
            online = (int(row["client_ns"]) + int(row["server_ns"])) / (1000 * n)
            p95 = np.percentile(elapsed[arm], 95, method="inverted_cdf") / 1000
            stats[arm] = (online, p95)
            external[arm].append((online, p95))
            if arm != "compact-deep":
                counts[arm] = {
                    "bytes": int(row["bytes"]),
                    "rounds": int(row["roundtrips"]) / n,
                    "peak_B": int(row["client_peak_B"]),
                    "batch": "five",
                }
        cpu, wall = stats["compact-deep"]
        for arm, (online, p95) in stats.items():
            if arm != "compact-deep":
                times[arm].append((online / cpu, p95 / wall))

    for arm, runs in external.items():
        if arm != "compact-deep":
            counts[arm]["online_us"], counts[arm]["local_p95_us"] = map(
                median, zip(*runs)
            )
    for arm, runs in times.items():
        counts[arm]["cpu_ratio"], counts[arm]["p95_ratio"] = map(median, zip(*runs))
    bench.write_csv(
        OUT / "comparison-five-anchor.csv",
        [
            {
                "arm": "compact-deep",
                "rep": rep,
                "online_us": val[0],
                "local_p95_us": val[1],
            }
            for rep, val in enumerate(external["compact-deep"])
        ],
    )
    assert set(counts) == set(METHODS)
    bench.write_csv(
        OUT / "comparison-new72h.csv", [dict(arm=a, **counts[a]) for a in METHODS]
    )
    return counts


def color(arm):
    return GREEN if arm == "compact-deep" else INK


def base_ax(ax, arms):
    ax.set_ylim(len(arms) - 0.5, -0.5)
    ax.set_yticks(range(len(arms)))
    ax.set_yticklabels([])
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, labelcolor=MUTED)
    ax.grid(axis="x", color="#e1e7ea", linewidth=0.7)
    ax.set_axisbelow(True)


def save(fig, name):
    path = OUT / "figures"
    path.mkdir(exist_ok=True)
    for ext in ("png", "pdf"):
        fig.savefig(path / f"{name}.{ext}", dpi=180, facecolor="white")
    plt.close(fig)


def overview(data):
    # Labels get a dedicated column. The logs retain both close competitors and expensive controls.
    fig, axes = plt.subplots(1, 3, figsize=(12, 6.7))
    fig.subplots_adjust(left=0.225, right=0.934, top=0.79, bottom=0.19, wspace=0.42)
    fig.text(0.03, 0.925, "11 种方法验证同一批 Farcaster 查询", fontsize=19, color=INK)
    fig.text(
        0.03,
        0.865,
        "时间留出 72 小时  ·  60,634 次查询  ·  每调用方 1 MiB 缓存上限  ·  数值越小越好",
        fontsize=11,
        color=MUTED,
    )
    metrics = [
        ("bytes", "双向流量（MB）", 1e6, [20, 100, 500], [16, 2500]),
        ("cpu_ratio", "平均在线 CPU / 自适应", 1, [0.6, 1, 3, 10], [0.5, 20]),
        ("p95_ratio", "本地查询 P95 / 自适应", 1, [0.6, 1, 3, 10], [0.4, 20]),
    ]
    for ax, (key, title, scale, ticks, limits) in zip(axes, metrics):
        base_ax(ax, METHODS)
        ax.set_xscale("log")
        ax.set_xlim(limits)
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_major_formatter(ScalarFormatter())
        ax.tick_params(which="minor", bottom=False)
        ax.set_title(title, loc="left", color=INK, fontsize=11, pad=12)
        if key != "bytes":
            ax.axvline(1, lw=1, color="#91b2aa")
        for y, arm in enumerate(METHODS):
            v = data[arm][key] / scale
            ax.scatter(v, y, s=40 if y == 0 else 24, color=color(arm), zorder=3)
            ax.annotate(
                f"{v:,.2f}" if key == "bytes" else f"{v:.3f}×",
                (v, y),
                xytext=(6, 0),
                textcoords="offset points",
                va="center",
                fontsize=9,
                color=color(arm),
            )
        for y in [4.5, 6.5, 9.5]:
            ax.axhline(y, color="#d3dce1", lw=0.8)
    axes[0].set_yticklabels(METHODS.values(), color=INK)
    axes[0].tick_params(axis="y", pad=13)
    axes[0].get_yticklabels()[0].set_color(GREEN)
    fig.text(
        0.03,
        0.105,
        "三列均为对数刻度。时间指标以同一遍的自适应为 1，取三遍比值的中位数。小于 1 表示对手更快。",
        color=MUTED,
        fontsize=10,
    )
    fig.text(
        0.03,
        0.060,
        "前七项同进程轮换。后四项与自适应另行同进程轮换。P95 覆盖本地查询，索引写维护 CPU 在报告中单列。",
        color=MUTED,
        fontsize=10,
    )
    save(fig, "holdout-methods")


def transport():
    rows = read(OUT / "transport-paired.csv")
    peers = [
        "pickle-demand",
        "compact-frontier",
        "compact-leaf",
        "journal-frontier-4",
        "compact-whole",
        "compact-depth4",
    ]
    fig, axes = plt.subplots(1, 3, figsize=(11.8, 4.95), sharex=True)
    fig.subplots_adjust(left=0.22, right=0.97, top=0.72, bottom=0.24, wspace=0.1)
    fig.text(
        0.03, 0.91, "低带宽下，自适应相对 PICKLE 的传输时间缩短", color=INK, fontsize=19
    )
    fig.text(
        0.03,
        0.83,
        "同一批 256 次查询  ·  真实 TCP 收发  ·  每个点为一遍的平均配对差额  ·  左侧表示自适应传得更快",
        color=MUTED,
        fontsize=10,
    )
    for ax, (link, label) in zip(
        axes,
        [
            ("1mbps-4ms", "1 Mbit/s · 4 ms"),
            ("10mbps-10ms", "10 Mbit/s · 10 ms"),
            ("loopback", "本机无整形"),
        ],
    ):
        base_ax(ax, peers)
        ax.axvline(0, color=INK, lw=1)
        ax.set_title(label, fontsize=12, color=INK)
        for y, arm in enumerate(peers):
            pts = [
                float(r["deep_minus_arm_mean_ms"])
                for r in rows
                if r["arm"] == arm and r["link"] == link
            ]
            assert len(pts) == 3
            ax.hlines(y, min(pts), max(pts), color="#7995a3", lw=2)
            ax.scatter(pts, [y] * 3, color=GREEN, s=22, alpha=0.78, zorder=3)
    axes[0].set_yticklabels([METHODS[a] for a in peers], color=INK)
    axes[0].tick_params(axis="y", pad=10)
    fig.text(
        0.03,
        0.10,
        "横轴为自适应减对手的传输时间（ms）。各子图共用刻度。链路由用户态限速及延时，计时只覆盖报文收发。",
        fontsize=10,
        color=MUTED,
    )
    fig.text(
        0.03,
        0.050,
        "简单叶规则仅 10/256 次应答大小有别。10 Mbit/s 档校准偏快，快速链路上的微小差额应结合噪声对照解读。",
        fontsize=10,
        color=MUTED,
    )
    save(fig, "tcp-paired")


if __name__ == "__main__":
    font = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
    if font.exists():
        font_manager.fontManager.addfont(str(font))
    plt.rcParams.update(
        {
            "font.family": [
                "Hiragino Sans GB" if font.exists() else "Noto Sans CJK SC",
                "sans-serif",
            ],
            "font.weight": 300,
            "font.size": 10,
            "axes.unicode_minus": False,
            "pdf.fonttype": 42,
        }
    )
    overview(combined())
    transport()
