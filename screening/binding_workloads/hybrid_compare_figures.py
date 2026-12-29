"""Draw the Farcaster and USDC comparison figures from paired whole-replay results."""

import csv
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).resolve().parents[2] / "results" / "hybrid-4k"
INK, MUTED, GREEN, RULE = "#18334a", "#476278", "#007d67", "#dae3e6"
GROUPS = (
    ("整套系统", (("rent", "组合版 · 按实际字节切换"),)),
    (
        "已发表机制移植",
        (
            ("pickle-demand", "PICKLE 按需"),
            ("compact-cache", "V²FS 页 · 传输及缓存去填充"),
            ("sparse-wire", "V²FS 页 · 传输去填充"),
            ("fixed", "V²FS 页 · 完整 4 KiB"),
        ),
    ),
    (
        "固定策略",
        (
            ("full-roster-delta", "整表同步＋差分"),
            ("cached-points", "带缓存点证明"),
            ("fresh-points", "独立点证明"),
            ("compact-leaf", "固定叶规则"),
        ),
    ),
    (
        "自适应贡献对照",
        (
            ("count", "切换依据 · 查询次数"),
            ("capacity", "切换依据 · 能装下就同步"),
            ("compact-deep", "本方组件 · 始终局部修补"),
        ),
    ),
    (
        "原图其他目录规则",
        (
            ("compact-depth4", "最多下探四层"),
            ("journal-frontier-4", "增量更新（最多四片）"),
            ("compact-whole", "整目录差分"),
            ("compact-frontier", "直接补原位置"),
        ),
    ),
)


def load(name):
    with (OUT / name).open() as f:
        return list(csv.DictReader(f))


def rows_by_arm(records):
    lookup = {r["arm"]: r for r in records}
    assert (
        len(lookup) == len(records)
        and {"rent", "count", "capacity", "pickle-demand", "compact-deep"}
        <= lookup.keys()
    )
    known = {arm for _, group in GROUPS for arm, _ in group}
    assert not (lookup.keys() - known), lookup.keys() - known
    return lookup


def panel(ax, records, title):
    rows = rows_by_arm(records)
    ours = int(rows["rent"]["bytes"])
    top = max(int(r["bytes"]) for r in records)
    height = 0
    ax.set_xlim(0, 1)
    ax.axis("off")
    ax.text(0, height, title, fontsize=13, color=INK, va="top")
    height += 1.16
    lift = float(rows["pickle-demand"]["saved_vs_arm_pct"])
    runtime = float(rows["rent"]["cpu_s"])
    ax.text(
        0,
        height,
        f"对 PICKLE 省 {lift:.2f}% 流量　·　组合版共 {ours / 1e6:.3f} MB / {runtime:.3f} s CPU",
        fontsize=10.4,
        color=GREEN,
        va="center",
    )
    height += 1.18
    for x, label in (
        (0, "方法"),
        (0.63, "流量 MB"),
        (0.82, "组合版节流"),
        (0.995, "CPU 差 ms"),
    ):
        ax.text(
            x,
            height,
            label,
            ha="left" if x == 0 else "right",
            va="center",
            fontsize=8.6,
            color=MUTED,
        )
    height += 0.60
    for caption, group in GROUPS:
        active = [(k, n) for k, n in group if k in rows]
        if not active:
            continue
        ax.hlines(height, 0, 1, color=RULE, lw=0.7)
        height += 0.52
        ax.text(0, height, caption, va="center", fontsize=8.1, color=MUTED)
        height += 0.87
        for arm, label in active:
            r = rows[arm]
            amount = int(r["bytes"])
            saved = 100 * (amount - ours) / amount
            assert abs(saved - float(r["saved_vs_arm_pct"])) < 0.001
            color = GREEN if arm == "rent" else INK
            ax.text(0.005, height, label, color=color, va="center", fontsize=9.2)
            ax.barh(
                height,
                0.092 * amount / top,
                left=0.435,
                height=0.32,
                color=GREEN if arm == "rent" else "#b2c4c9",
            )
            ax.text(
                0.63,
                height,
                f"{amount / 1e6:.3f}",
                color=color,
                va="center",
                ha="right",
                fontsize=9,
            )
            delta = float(r["rent_minus_arm_ms"])
            if saved == 0:
                saving_text = "持平"
            elif abs(saved) < 0.01:
                saving_text = f"{saved:+.4f}%"
            else:
                saving_text = f"{saved:+.2f}%"
            for x, value in ((0.82, saving_text), (0.995, f"{delta:+,.1f}")):
                ax.text(
                    x,
                    height,
                    "—" if arm == "rent" else value,
                    ha="right",
                    va="center",
                    fontsize=9,
                    color=color,
                )
            height += 1
        height += 0.12
    ax.set_ylim(height - 0.15, -0.05)
    return height


def chart(name, title, panels, note):
    fig, axes = plt.subplots(
        1, len(panels), squeeze=False, figsize=(8.7 * len(panels), 8.8)
    )
    fig.subplots_adjust(left=0.04, right=0.985, bottom=0.10, top=0.865, wspace=0.13)
    fig.text(0.04, 0.95, title, fontsize=20, color=INK)
    fig.text(
        0.04,
        0.906,
        "每会话 1 MiB  ·  节流为正表示组合版少传  ·  CPU 差为正表示组合版多用 CPU",
        fontsize=10.4,
        color=MUTED,
    )
    for ax, (caption, data) in zip(axes.flat, panels):
        panel(ax, data, caption)
    fig.text(0.04, 0.043, note, fontsize=9.2, color=MUTED)
    for suffix in ("png", "pdf"):
        fig.savefig(OUT / f"{name}.{suffix}", dpi=170, facecolor="white")
    plt.close(fig)


def usdc_chart(file, name, layout):
    rows = load(file)
    panels = [
        (caption, [r for r in rows if r["workload"] == w])
        for w, caption in (
            ("usdc-caller", "直接调用合约共享缓存"),
            ("usdc-payer", "假设 137 个付款人分别持有缓存"),
        )
    ]
    chart(
        name,
        f"Disperse–USDC　|　{layout}",
        panels,
        "两侧回放相同的 20,354 次真实读取和 126 次管理写入。每列分别冷启，付款人分缓存属于部署敏感性。",
    )


def main():
    font = (
        "Hiragino Sans GB"
        if Path("/System/Library/Fonts/Hiragino Sans GB.ttc").exists()
        else "Noto Sans CJK SC"
    )
    plt.rcParams.update(
        {
            "font.family": [font, "sans-serif"],
            "font.weight": 300,
            "pdf.fonttype": 42,
            "axes.unicode_minus": False,
        }
    )
    chart(
        "farcaster",
        "Farcaster　|　4 KiB 页",
        [("25 个调用方，60,634 次真实读取", load("farcaster-summary.csv"))],
        "整表超出缓存预算。CPU 取同轮整段进程耗时的配对差中位数，三轮重复。",
    )
    usdc_chart("usdc-summary.csv", "usdc-original", "原图目录布局")
    usdc_chart("smallpage-cached-summary.csv", "usdc", "4 KiB 页")


if __name__ == "__main__":
    main()
