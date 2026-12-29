"""Rebuild the Farcaster traffic figure from matched whole-trace ledgers."""
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

OUT = Path(__file__).resolve().parent
RESULTS = OUT.parent


def matched(path):
    with path.open(newline="") as src:
        return [row for row in csv.DictReader(src)
                if row["period_days"] == "1" and row["scope"] == "all"]


def load_rows():
    archive = {r["method_id"]: r for r in matched(RESULTS / "cache-lifetime/analysis-comparison.csv")}
    ext = {r["baseline"]: r for r in matched(RESULTS / "system-factors/extended-comparison.csv")}
    ours = int(archive["proofcache"]["traffic_B"])
    data = []
    for key, label in [("proofcache", "ACRIMP"), ("cmp-router", "Cached compact proofs"),
                       ("pickle-demand", "PICKLE port"), ("miller-both-side", "Miller port"),
                       ("jmt", "Native JMT + cache")]:
        assert int(archive[key]["queries"]) == 66513
        data.append((key, label, int(archive[key]["traffic_B"]), "cache-lifetime/analysis-comparison.csv"))
    for key, label in [("cached-points", "Cached point proofs"), ("compact-cache", "V²FS page-cache port")]:
        assert int(ext[key]["ours_B"]) == ours and ext[key]["ours"] == "proofcache"
        data.append((key, label, int(ext[key]["baseline_B"]), "system-factors/extended-comparison.csv"))
    row = json.loads((OUT / "summary.json").read_text())
    assert int(row["queries"]) == 66513 and int(row["crimp_B"]) == ours
    data.append(("iavl", "Native IAVL + cache", int(row["iavl_B"]), "native-iavl/summary.json"))
    mpt = json.loads((RESULTS / "month-mpt/summary.json").read_text())
    assert int(mpt["crimp_B"]) == ours
    data.append(("mpt", "MPT + cache", int(mpt["mpt_B"]), "month-mpt/summary.json"))
    return ours, sorted(data, key=lambda r: r[2])


def main():
    ours, data = load_rows()
    with (OUT / "figure-data.csv").open("w", newline="") as dest:
        writer = csv.writer(dest, lineterminator="\n")
        writer.writerow(["method_id", "label", "traffic_B", "crimp_saves_pct", "source_within_results"])
        for key, label, traffic, source in data:
            writer.writerow([key, label, traffic, "" if key == "proofcache" else
                             f"{100*(traffic-ours)/traffic:.6f}", source])

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 8.5,
                         "pdf.fonttype": 42, "axes.linewidth": .6})
    fig, ax = plt.subplots(figsize=(6.25, 3.05), layout=None)
    fig.subplots_adjust(left=.27, right=.74, bottom=.18, top=.85)
    rows = range(len(data))
    colors = ["#173f87" if key == "proofcache" else "#78869a" for key, *_ in data]
    ax.barh(rows, [r[2]/1e6 for r in data], height=.58, color=colors, zorder=2)
    ax.set_yticks(rows, [r[1] for r in data])
    ax.set_ylim(len(data)-.5, -.5)
    ax.set_xlim(left=0)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5, integer=True))
    ax.grid(axis="x", color="#d3d6da", linewidth=.6, zorder=0)
    ax.set_xlabel("Request + reply traffic (decimal MB)")
    ax.tick_params(axis="y", length=0)
    ax.tick_params(axis="x", direction="out", length=2)
    ax.spines[["right", "top", "left"]].set_visible(False)
    for col, title in [(1.12, "MB"), (1.51, "ACRIMP saves")]:
        ax.text(col, 1.03, title, ha="right", va="bottom", fontweight="bold", transform=ax.transAxes)
    for i, (key, _, traffic, _) in enumerate(data):
        f = {"fontweight": "bold", "color": "#173f87"} if key == "proofcache" else {}
        for col, value in [(1.12, f"{traffic/1e6:.2f}"), (1.51, "—" if key == "proofcache" else
                            f"{(traffic-ours)/traffic*100:.2f}%")]:
            ax.text(col, i, value, va="center", ha="right", transform=ax.get_yaxis_transform(), **f)
    fig.text(.022, .958, "Farcaster  ·  30 days  ·  66,513 queries  ·  1 MiB per caller, cleared daily",
             va="top", fontweight="bold", fontsize=9.5)
    fig.savefig(OUT / "figure.pdf", metadata={"CreationDate": None, "ModDate": None})
    fig.savefig(OUT / "figure.png", dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    main()
