"""Compare methods within each observed workload, with independent MB axes."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .supplement_audit import OUT


def records(directory, name="summary.csv"):
    with (OUT.parent / directory / name).open() as f:
        return list(csv.DictReader(f))


def panel(ax, values, title, xmax, digits):
    colors = {"自适应修补": "#097b69", "整名单＋差分": "#a34e24"}
    labels = list(values)
    ax.barh(
        labels,
        values.values(),
        height=0.52,
        color=[colors.get(k, "#8ca0ae") for k in labels],
    )
    ax.invert_yaxis()
    ax.set_xlim(0, xmax)
    ax.set_title(title, loc="left", fontsize=13, color="#19334b", pad=18)
    ax.grid(axis="x", color="#e3e8eb", linewidth=0.7)
    ax.set_axisbelow(True)
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, labelcolor="#40596a")
    ax.set_xlabel("双向应用流量（MB）", color="#40596a")
    for i, value in enumerate(values.values()):
        ax.annotate(
            f"{value:.{digits}f}",
            (value, i),
            xytext=(4, 0),
            textcoords="offset points",
            va="center",
            fontsize=9,
            color="#19334b",
        )


def main():
    pages = {r["arm"]: int(r["bytes"]) / 1e6 for r in records("page4k")}
    usdc = {
        r["arm"]: int(r["bytes"]) / 1e6
        for r in records("independent-confirmation")
        if r["split"] == "caller"
    }
    roster = next(r for r in records("roster-confirmation") if r["split"] == "caller")
    assert int(roster["deep_B"]) == round(usdc["compact-deep"] * 1e6)
    font = (
        "Hiragino Sans GB"
        if Path("/System/Library/Fonts/Hiragino Sans GB.ttc").is_file()
        else "Noto Sans CJK SC"
    )
    plt.rcParams.update(
        {"font.family": [font, "sans-serif"], "pdf.fonttype": 42, "font.size": 10}
    )
    fig, axes = plt.subplots(1, 2, figsize=(12, 5.6))
    fig.subplots_adjust(left=0.160, right=0.963, top=0.76, bottom=0.22, wspace=0.61)
    fig.text(
        0.028, 0.918, "两条真实轨迹，同一业务内逐项比较", fontsize=19, color="#19334b"
    )
    fig.text(
        0.028,
        0.850,
        "每个会话 1 MiB 持久缓存上限，按执行顺序冷启回放；各子图使用各自的 MB 刻度。",
        color="#40596a",
    )
    panel(
        axes[0],
        {
            "4 KiB 完整页": pages["fixed"],
            "传输去填充": pages["sparse-wire"],
            "传输和缓存去填充": pages["compact-cache"],
            "无缓存点证": pages["fresh-points"],
            "带缓存点证": pages["cached-points"],
            "PICKLE 按需": pages["pickle-demand"],
            "简单叶规则": pages["compact-leaf"],
            "自适应修补": pages["compact-deep"],
        },
        "Farcaster   ·   60,634 次查询",
        168,
        2,
    )
    panel(
        axes[1],
        {
            "PICKLE 按需": usdc["pickle-demand"],
            "最多下探四层": usdc["compact-depth4"],
            "增量更新（最多四片）": usdc["journal-frontier-4"],
            "简单叶规则": usdc["compact-leaf"],
            "自适应修补": usdc["compact-deep"],
            "整目录差分": usdc["compact-whole"],
            "整名单＋差分": int(roster["roster_B"]) / 1e6,
        },
        "Disperse–USDC   ·   20,354 次查询",
        4,
        4,
    )
    fig.text(
        0.028,
        0.095,
        "左图所有方法共同使用细分小页后的新认证根。右图按真实调用合约共用缓存，名单从 250 项增至 330 项。",
        color="#40596a",
    )
    fig.text(
        0.028,
        0.046,
        "页方案移植 V²FS 的页新鲜度验证机制；两种去填充方式都无损。每组的 CPU、全部对手及付款人敏感性见实验原表。",
        color="#40596a",
    )
    for ext in ("png", "pdf"):
        fig.savefig(OUT / ("matched-workloads." + ext), dpi=180)
    plt.close(fig)


if __name__ == "__main__":
    main()
