"""Build the whole-service/switch table and the observed-service figure from the measured runs."""
import csv
import json
from pathlib import Path

import matplotlib.pyplot as plt

ROOT = Path(__file__).resolve().parent
SERVICES = {
    "farcaster": "Farcaster validator",
    "ubi": "UBI first window",
    "ubi-ext": "UBI extension",
    "disperse": "Disperse / USDC",
    "disperse-q4": "Disperse prior quarter",
}
ARMS = {
    "compact-deep": "ACRIMP",
    "compact-leaf": "强简单叶",
    "pickle-demand": "PICKLE 按需移植",
    "compact-depth1": "最多补一层",
    "compact-depth2": "最多补两层",
}


def main():
    rows = []
    for tag, title in SERVICES.items():
        with (ROOT / f"bench-{tag}-summary.csv").open() as f:
            rows.extend(dict(service=title, **r) for r in csv.DictReader(f) if r["group"] in ("all", "switch"))
    with (ROOT / "real-service-table.md").open("w") as f:
        f.write("# 真实服务逐项核验\n\n1 MiB 每客户端，4 KiB 页。总 CPU 为三轮本机进程时间的中位数。"
                "整项包括期初建树、每次写入、客户端和发布端维护。换址只计沿用完整缓存历史的查询。"
                "差值为三轮配对差的中位数。流量为请求加回复的序列化字节。正节省表示 ACRIMP 少传，正 CPU 差表示 ACRIMP 多耗时。\n")
        for title in SERVICES.values():
            f.write(f"\n## {title}\n\n| 范围 | 方法 | 查询数 | 流量 B | CPU ms | ACRIMP 净省 B | 节省率 | CPU 差 ms |\n"
                    "|---|---|---:|---:|---:|---:|---:|---:|\n")
            for group in ("all", "switch"):
                for r in rows:
                    if r["service"] != title or r["group"] != group:
                        continue
                    saving = float(r["deep_saved_pct"])
                    dcpu = 1000 * float(r["paired_deep_extra_cpu_s"])
                    f.write(f"| {('全部' if group=='all' else '换地址')} | {ARMS[r['arm']]} | {int(r['queries']):,} | {int(r['bytes']):,} | "
                            f"{1000*float(r['cpu_s']):.2f} | {int(r['deep_saved_B']):+,} | {saving:+.3f}% | {dcpu:+.2f} |\n")
        f.write("\n## 可装入 1 MiB 的布尔名册：固定快照与按需增量\n\n"
                "同树同根。首次下载完整名单，后续有变化时只收增量；两法都核验每次查询位置。"
                "CPU 给出各自三轮的中位数。\n\n"
                "| 服务 | 范围 | ACRIMP B | 快照 B | ACRIMP CPU ms | 快照 CPU ms | 快照峰值 B |\n"
                "|---|---|---:|---:|---:|---:|---:|\n")
        for tag in ("ubi", "ubi-ext", "disperse", "disperse-q4"):
            snap = json.loads((ROOT / f"snapshot-{tag}.json").read_text())
            for group, label in (("all", "全部"), ("switch", "换地址")):
                q = snap["summary"][group]
                f.write(f"| {SERVICES[tag]} | {label} | {q['deep_bytes']:,} | {q['bytes']:,} | "
                        f"{1000*q['deep_cpu_median_s']:.2f} | {1000*q['cpu_median_s']:.2f} | "
                        f"{snap['max_resident_with_reserve_B']:,} |\n")
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.2), sharey=True, layout="constrained")
    rivals = list(ARMS)[1:]
    names = ["Strong leaf", "PICKLE port", "Max. 1 level", "Max. 2 levels"]
    colors = ["#125f72", "#e08032", "#697284", "#619e9d"]
    for ax, group, heading in zip(axes, ("all","switch"), ("All service queries","Address switches")):
        for j, (arm, label, color) in enumerate(zip(rivals, names, colors)):
            samples = [next(float(r["deep_saved_pct"]) for r in rows if r["service"]==s and r["arm"]==arm and r["group"]==group) for s in SERVICES.values()]
            ax.scatter(samples, [i + (j-1.5)*.13 for i in range(len(samples))], color=color, s=36, label=label, zorder=3)
        ax.axvline(0, color="#666", lw=1)
        ax.grid(axis="x", color="#e2e4e4", lw=.8)
        ax.set_title(heading, loc="left")
        ax.set_xlabel("Wire savings vs. named rival (%)")
        ax.set_yticks(range(len(SERVICES)), list(SERVICES.values()))
    ax = axes[2]
    for i, tag in enumerate(SERVICES):
        if tag == "farcaster":
            ax.text(1.22, i, "Table exceeds 1 MiB", fontsize=9, va="center")
            continue
        info = json.loads((ROOT / f"snapshot-{tag}.json").read_text())["summary"]["all"]
        ratio = info["deep_bytes"] / info["bytes"]
        ax.scatter([ratio], [i], color="#4b3c73", s=40, zorder=3)
        ax.annotate(f"{ratio:.2f}×", (ratio, i), xytext=(5, 4), textcoords="offset points", fontsize=9)
    ax.axvline(1, color="#666", linestyle="--", lw=1)
    ax.set_xlim(-.05, 3.2)
    ax.set_title("Whole-table synchronization", loc="left")
    ax.set_xlabel("Total ACRIMP proof bytes / snapshot bytes")
    axes[0].invert_yaxis()
    fig.legend(*axes[0].get_legend_handles_labels(), loc="outside lower center", ncol=4, frameon=False)
    fig.savefig(ROOT / "real-service-savings.png", dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    main()
