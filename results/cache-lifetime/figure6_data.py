"""Recompute the values plotted in Fig. 6 and the signature-service rows of Table S-IV.

Reads tracked ledgers only. Exits with an error if the coordinates written in
docs/figures/source/fig-empirical-overview.tex differ from the recomputed values.
"""
import csv
import gzip
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEX = HERE.parents[1] / "docs/figures/source/fig-empirical-overview.tex"
SIGNATURE_SERVICE = "00000000fc700472606ed4fa22623acf62c60553"
BASELINES = ("miller-both-side", "pickle-demand", "cmp-router")
PERIODS = (0, 7, 3, 1)


def totals(arm, period):
    out = defaultdict(int)
    with gzip.open(HERE / "outputs" / f"{arm}-{period}d-queries.csv.gz", "rt") as stream:
        for row in csv.DictReader(stream):
            size = int(row["request_B"]) + int(row["reply_B"])
            service = row["caller"] == SIGNATURE_SERVICE
            out["all"] += size
            out["service" if service else "others"] += size
            if service and row["type"] == "switch":
                out["service switches"] += size
    return out


def saved(ours, baseline):
    return round(100 * (baseline - ours) / baseline, 2)


def main():
    series = []
    ours = {period: totals("proofcache", period) for period in PERIODS}
    for arm in BASELINES:
        values = [saved(ours[p]["all"], totals(arm, p)["all"]) for p in PERIODS]
        series.append(values)
        print("panel a, ACRIMP vs", arm, dict(zip(PERIODS, values)))
    scopes = ("all", "others", "service", "service switches")
    for ours_arm, baseline_arm in (("proofcache", "cmp-router"), ("compact-deep", "compact-leaf")):
        left, right = totals(ours_arm, 1), totals(baseline_arm, 1)
        values = [saved(left[s], right[s]) for s in scopes]
        series.append(values)
        print("panel b,", ours_arm, "vs", baseline_arm)
        for scope, value in zip(scopes, values):
            print(f"  {scope}: {left[scope]:,} B vs {right[scope]:,} B, saved {value:+.2f}%")
    drawn = [[float(y) for _, y in re.findall(r"\((\d), (-?[\d.]+)\)", block)]
             for block in re.findall(r"coordinates \{(.*?)\};", TEX.read_text(), re.S)]
    assert drawn == series, f"update the figure source: {drawn} != {series}"
    print("figure source matches the ledgers")


if __name__ == "__main__":
    main()
