"""Regenerate whole-month figures and CSV from per-query packet-length ledgers."""
import csv
import gzip
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent
MONTH = "cache-lifetime/outputs/"
EXT = "system-factors/extended-ledgers/"
DAY = "-1d-queries.csv.gz"
GROUPS = {
    "Proposed method": [("ACRIMP", MONTH + "proofcache" + DAY)],
    "Native trees + project transport cache": [
        ("Hexary MPT", "month-mpt/mpt-queries.csv.gz"),
        ("JMT", "cache-lifetime/jmt-queries-1d.csv.gz"),
        ("IAVL / ICS-23", "native-iavl/iavl-queries.csv.gz")],
    "Research mechanisms adapted to this replay": [
        ("V²FS page-cache port", EXT + "compact-cache" + DAY),
        ("Kim ancestor port", "kim-ancestor/outputs/pair-1/kim-ancestor" + DAY),
        ("Strengthened Miller port", MONTH + "miller-both-side" + DAY),
        ("On-demand PICKLE port", MONTH + "pickle-demand" + DAY)],
    "Project engineering controls": [
        ("Cached point proofs", EXT + "cached-points" + DAY),
        ("Cached compact proofs", MONTH + "cmp-router" + DAY)],
}

def data():
    rows, trace = [], []
    for group, methods in GROUPS.items():
        for method, src in methods:
            request = reply = 0
            with gzip.open(RESULTS / src, "rt", newline="") as f:
                for i, q in enumerate(csv.DictReader(f), 1):
                    seq = q.get("seq") or q.get("ordinal") or q["index"]
                    block = int(q["block"]) if "block" in q else int(q["position"][:8], 16)
                    event = (block, int(q["day"]))
                    assert int(seq) == i
                    if not rows:
                        trace.append(event)
                    else:
                        assert trace[i-1] == event
                    request += int(q["request_B"])
                    reply += int(q["reply_B"])
            assert i == 66_513 and trace[-1][1] == 29
            total = request + reply
            if not rows:
                ours = total
            rows.append(dict(group=group, method=method, queries=i, request_B=request, reply_B=reply,
                             traffic_B=total, acrimp_saves_B=total-ours,
                             acrimp_saves_pct=round(100*(total-ours)/total, 6) if rows else "",
                             ledger_within_results=src))
    return rows

def main():
    rows = data()
    with (HERE/"figure-month.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    ink, blue, muted = "#15283d", "#105595", "#4d6071"
    plt.rcParams.update({"font.family":"DejaVu Sans", "font.size":11, "text.color":ink,
                         "axes.labelcolor":muted, "xtick.color":muted, "pdf.fonttype":42})
    fig = plt.figure(figsize=(10.6, 7.3), facecolor="white")
    ax = fig.add_axes([.369,.16,.421,.64])
    ax.set(xlim=(0, 90), ylim=(13.8, -.9), yticks=[], xticks=[0,20,40,60,80],
           xlabel="Application traffic (MB, decimal)")
    ax.grid(axis="x", color="#e5eaef", linewidth=.8)
    ax.set_axisbelow(True)
    for s in ax.spines.values(): s.set_visible(False)
    ax.tick_params(axis="x", length=0, labelsize=10)
    xpos = ax.get_yaxis_transform()
    def label(x,y,text,**kw):
        ax.text(x,y,text,transform=xpos,clip_on=False,va="center",**kw)
    fig.text(.045,.925,"Farcaster  |  Traffic over the full month",fontweight="bold",fontsize=23)
    fig.text(.046,.875,"66,513 queries  ·  30 consecutive days  ·  1 MiB per caller, cleared daily",fontsize=12,color=muted)
    fig.text(.845,.825,"Total MB",ha="right",fontsize=10,fontweight="bold")
    fig.text(.965,.825,"ACRIMP saves",ha="right",fontsize=10,fontweight="bold")
    group, y = None, -1
    for r in rows:
        if r["group"] != group:
            group=r["group"]
            y += 1.15
            label(-.765, y, group, ha="left",fontsize=10,color=blue,fontweight="bold")
        y += .94
        own = r["method"] == "ACRIMP"
        ax.barh(y, r["traffic_B"]/1e6,height=.43,color=blue if own else "#8599aa")
        label(-.735, y, r["method"],ha="left",fontsize=11,fontweight="bold" if own else "normal")
        label((.845-.369)/.421, y,f'{r["traffic_B"]/1e6:.2f}',ha="right",fontweight="bold" if own else "normal")
        label((.965-.369)/.421, y,"—" if own else f'{r["acrimp_saves_pct"]:.2f}%',ha="right",color=blue,fontweight="bold")
    fig.text(.045,.067,"Savings = (row traffic − ACRIMP traffic) / row traffic. Traffic counts serialized requests and replies.",fontsize=10,color=muted)
    fig.text(.045,.038,"Ports implement the cited mechanism for this workload; they are not measurements of the authors’ original systems.",fontsize=10,color=muted)
    fig.savefig(HERE/"figure-month.pdf", metadata={"CreationDate":None,"ModDate":None})
    fig.savefig(HERE/"figure-month.png", dpi=175)
    plt.close(fig)

if __name__ == "__main__":
    main()
