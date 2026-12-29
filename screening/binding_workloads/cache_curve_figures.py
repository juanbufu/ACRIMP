"""Consolidate measured cache-budget sweeps and draw the two three-panel figures."""
import csv
import json
from collections import defaultdict
from math import nan
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
from matplotlib import font_manager, pyplot as plt

from screening.daily_binding import replay as r

OUT = r.ROOT / "results/cache-curve"
JMT = r.ROOT / "results/native-jmt"
BUDGETS = (64, 128, 256, 384, 512, 1024, 4096, 32768)
PANELS = {"farcaster": "Farcaster", "usdc-caller": "USDC · 合约共享", "usdc-payer": "USDC · 付款人分开"}
ARM = {
    "proofcache": ("ACRIMP", "#007065", "o", "-"),
    "jmt-cache": ("原生 JMT（带缓存）", "#b55428", "s", "-"),
    "compact-cache": ("紧凑页（V²FS 移植）", "#7552a0", "^", "--"),
    "cached-points": ("普通缓存点证", "#416a99", "D", "-."),
    "compact-leaf": ("强简单叶规则", "#8b7416", "+", ":"),
    "fresh-points": ("独立点证（无持久缓存）", "#66696a", "x", ":"),
}


def load_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def panel_name(name):
    return name if name == "farcaster" else "usdc-" + name


def row(workload, arm, budget, status="measured", **fields):
    return dict(workload=workload, arm=arm, budget_KiB=budget, status=status, **fields)


def assemble():
    records = []
    for path in sorted(JMT.glob("ours-*-0.json")):
        d = json.loads(path.read_text())
        records.append(row(panel_name(d["workload"]), "proofcache", d["limit_B"] // 1024,
                           wire_B=d["bytes"], total_cpu_s=d["total_ns"] / 1e9,
                           peak_B=d["peak_B"], reps_at_budget=1, source=path.name,
                           queries=d["reads"], sessions=d["sessions"], bought_snapshots=d["enter_n"]))
    for d in load_csv(OUT / "proofcache-infeasible.csv"):
        for w in PANELS:
            records.append(row(w, "proofcache", int(d["budget_B"]) // 1024, "infeasible",
                               reps_at_budget=0, required_initial_B=d["required_initial_B"],
                               source="proofcache-infeasible.csv"))

    grouped = defaultdict(list)
    for filename in ("raw-runs.csv", "jmt-384.csv"):
        for d in load_csv(JMT / filename):
            if d["arm"] == "cache":
                workload = "farcaster" if d["workload"] == "farcaster" else panel_name(d["deployment"])
                grouped[workload, int(d["budget_B"]) // 1024].append((d, filename))
    for (w, budget), group in grouped.items():
        first, filename = group[0]
        assert len({(x["bytes"], x["peak_client_B"], x["answer_digest"]) for x, _ in group}) == 1
        assert len({x["rep"] for x, _ in group}) == len(group)
        records.append(row(w, "jmt-cache", budget,
                           wire_B=int(first["bytes"]), total_cpu_s=median(int(x["total_ns"]) for x, _ in group)/1e9,
                           peak_B=int(first["peak_client_B"]), reps_at_budget=len(group), source=filename,
                           queries=int(first["queries"]), exact_hits=int(first["exact_hits"]),
                           hash_refs=int(first["hash_refs"])))

    for d in load_csv(OUT / "controls-summary.csv"):
        status = d["status"]
        budget = int(d["budget_KiB"])
        count = int(d.get("reps") or d.get("repetitions") or 1) if status == "measured" else 0
        extra = {k: d[k] for k in ("wire_B", "total_cpu_s", "peak_B", "fetches", "page_evictions",
                                   "queries", "sessions") if d.get(k) != "" and k in d}
        if status == "infeasible" and d.get("initial_cache_B"):
            extra["required_initial_B"] = d["initial_cache_B"]
        records.append(row(d["workload"], d["arm"], budget, status, reps_at_budget=count,
                           source="controls-summary.csv", **extra))

    indexed = {(x["workload"], x["arm"], x["budget_KiB"]): x for x in records}
    assert len(indexed) == len(records)
    for d in load_csv(JMT / "paired-summary.csv"):
        w = panel_name(d["workload"])
        for arm, size, cpu in (("proofcache", d["proofcache_B"], d["ours_cpu_s"]),
                               ("jmt-cache", d["jmt_cache_B"], d["jmt_cpu_s"])):
            entry = indexed[w, arm, 1024]
            assert int(size) == int(entry["wire_B"])
            entry.update(total_cpu_s=float(cpu), reps_at_budget=3, source=entry["source"]+" + paired-summary.csv")

    expected = {(w, a, b) for w in PANELS for a in ARM for b in BUDGETS}
    assert set(indexed) == expected, (expected - set(indexed), set(indexed) - expected)
    for (w, a, b), x in indexed.items():
        if x["status"] == "infeasible":
            assert not x.get("wire_B") and not x.get("total_cpu_s")
        else:
            assert int(x["wire_B"]) > 0 and float(x["total_cpu_s"]) > 0
            assert int(x["peak_B"]) <= b * 1024
    return indexed


def draw(indexed, metric, name, unit, divisor):
    font_path = Path.home() / "Library/Fonts/NotoSansSC.ttf"
    if font_path.exists():
        font_manager.fontManager.addfont(font_path)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=font_path).get_name()
    plt.rcParams.update({"axes.unicode_minus": False, "pdf.fonttype": 42, "font.size": 10})
    fig, axes = plt.subplots(1, 3, figsize=(15.2, 5.5))
    fig.subplots_adjust(top=.69, bottom=.28, left=.065, right=.984, wspace=.24)
    fig.text(.063, .936, "每会话缓存预算与" + ("双向流量" if metric == "wire_B" else "两端 CPU 时间"),
             fontsize=20, weight="bold")
    fig.text(.064, .865, "同一执行顺序和验证目标    ·    每栏按自身规模设纵轴    ·    横轴为以 2 为底的对数刻度",
             fontsize=11, color="#515a61")
    for ax, (workload, title) in zip(axes, PANELS.items(), strict=True):
        for i, (arm, (label, color, marker, line)) in enumerate(ARM.items()):
            values = [indexed[workload, arm, b] for b in BUDGETS]
            y = [float(v[metric])/divisor if v["status"] != "infeasible" else nan for v in values]
            ax.plot(BUDGETS, y, label=label, color=color, marker=marker, markerfacecolor="white",
                    markeredgewidth=1.5, markersize=7 if arm in ("proofcache","compact-leaf") else 5,
                    linestyle=line, linewidth=2 if i < 2 else 1.4, zorder=6 if arm == "compact-leaf" else 3)
        ax.set_xscale("log", base=2)
        ax.set_xlim(51, 41800)
        tick_labels = [f"{b}K" if b < 1024 else f"{b // 1024} MiB" for b in BUDGETS]
        ax.set_xticks(BUDGETS, tick_labels, rotation=45, ha="right", fontsize=8.5)
        ax.set_ylim(bottom=0)
        ax.set_title(title, loc="left", fontsize=14, weight="bold")
        ax.set_xlabel("每会话缓存上限（K = KiB）")
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#dde1e4", linewidth=.75)
        ax.spines[["right", "top"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color("#9da4a8")
        ax.tick_params(length=3, color="#9da4a8")
    axes[0].set_ylabel(unit)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper left", bbox_to_anchor=(.058,.85),
               ncol=6, frameon=False, fontsize=10, handlelength=2.6, columnspacing=1.45)
    ranges = []
    for arm in ARM:
        sets = {tuple(b for b in BUDGETS if indexed[w,arm,b]["status"]=="infeasible") for w in PANELS}
        if sets != {()}:
            assert len(sets)==1, "N/A text requires workload-specific labels"
            subset = next(iter(sets))
            ranges.append(f"{ARM[arm][0]} {subset[0]}–{subset[-1]}" if len(subset)>1 else f"{ARM[arm][0]} {subset[0]}")
    fig.text(.064,.115,"N/A（无法初始化，单位 KiB）    " + "    ·    ".join(ranges),color="#424c50",fontsize=9.3)
    note = ("相邻点连线辅助阅读。Farcaster 的强简单叶与 ACRIMP 流量接近，两条线重叠。"
            if metric=="wire_B" else
            "1 MiB 的 ACRIMP/JMT 为 3 轮中位数。各预算的重复数见 CSV。微小差额受本机计时波动影响。")
    fig.text(.064,.06,note+"  独立点证仅在 1 MiB 实测，虚线作无缓存参照。",fontsize=9.3,color="#424c50")
    for ext in ("png","pdf"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=180)
    plt.close(fig)


def main():
    indexed = assemble()
    rows = [indexed[w,a,b] for w in PANELS for a in ARM for b in BUDGETS]
    fields = list(dict.fromkeys(k for entry in rows for k in entry))
    with (OUT / "curve.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fields)
        writer.writeheader()
        writer.writerows(rows)
    draw(indexed, "wire_B", "wire", "双向应用流量（MB，10⁶ B）", 1e6)
    draw(indexed, "total_cpu_s", "cpu", "客户端和服务端总 CPU（秒）", 1)


if __name__ == "__main__":
    main()
