"""Separate four disjoint groups after the two full replays, keeping cache history."""
import csv
import gzip
from collections import Counter
from contextlib import ExitStack
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(__file__).resolve().parent
SRC = OUT.parent / "cache-lifetime"
CALLER = "00000000fc700472606ed4fa22623acf62c60553"
groups = [Counter() for _ in range(4)]
labels = ["Signature service · address switch", "Signature service · other reads",
          "Other callers · address switch", "Other callers · other reads"]
with ExitStack() as files:
    raw = [csv.DictReader(files.enter_context(gzip.open(
        SRC / "outputs" / f"compact-{arm}-1d-queries.csv.gz", "rt")))
        for arm in ("leaf", "deep")]
    for a, b in zip(*raw, strict=True):
        assert all(a[k] == b[k] for k in ("seq", "block", "day", "caller", "type", "cold"))
        i = 2 * (a["caller"] != CALLER) + (a["type"] != "switch")
        groups[i].update(n=1, leaf=int(a["request_B"])+int(a["reply_B"]),
                         adaptive=int(b["request_B"])+int(b["reply_B"]))
with (SRC / "analysis-comparison.csv").open() as f:
    month = {r["method_id"]: int(r["traffic_B"]) for r in csv.DictReader(f)
             if r["period_days"] == "1" and r["scope"] == "all"}
assert sum(g["n"] for g in groups) == 66513
for k, col in (("leaf","compact-leaf"), ("adaptive","compact-deep")):
    assert sum(g[k] for g in groups) == month[col]
net = [g["leaf"] - g["adaptive"] for g in groups]
with (OUT / "selector.csv").open("w") as f:
    writer = csv.writer(f)
    writer.writerow(["scope","queries","leaf_B","adaptive_B","net_saved_B","pct_of_own_leaf_traffic"])
    for name,g,delta in zip(labels,groups,net):
        writer.writerow([name,g["n"],g["leaf"],g["adaptive"],delta,100*delta/g["leaf"]])

fig, ax = plt.subplots(figsize=(9.5,4.2))
fig.subplots_adjust(left=.34, right=.95, top=.74, bottom=.24)
fig.text(.04,.92,"Where did adaptive depth selection save bytes?",size=17,weight="bold")
fig.text(.04,.83,"Same tree and codec; only the stopping rule changes. Four disjoint groups from one 30-day replay.",size=10)
ax.barh(range(4),net,color=["#12526B","#9FB8C3","#6D9DAE","#9FB8C3"],height=.49)
ax.set_yticks(range(4),labels); ax.invert_yaxis(); ax.set_xlim(0,109000)
for i,(x,g) in enumerate(zip(net,groups)):
    ax.text(x+1300,i,f"{x:,} B",va="center",weight="bold",size=10)
ax.set_xticks([0,25000,50000,75000,100000],["0","25","50","75","100"])
ax.set_xlabel("Net traffic avoided versus the leaf-only rule (decimal kB)")
ax.grid(axis="x",color="#e7e9eb"); ax.set_axisbelow(True)
ax.spines[:].set_visible(False); ax.tick_params(length=0,pad=5)
fig.text(.04,.04,f"Total: {sum(net):,} B saved. The signature service's {groups[0]['n']:,} address switches supplied {100*net[0]/sum(net):.1f}% of that total.",size=10)
for ext in ("png","pdf"):
    fig.savefig(OUT / ("selector."+ext),dpi=170)
