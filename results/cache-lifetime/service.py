"""Track the already identified validator; no filtering before running the replay."""
import csv
import gzip
from pathlib import Path
from collections import Counter

D = Path(__file__).parent
VALIDATOR = "00000000fc700472606ed4fa22623acf62c60553"
result = []
for period in (0, 1, 3, 7):
    stats = {}
    for arm in ("compact-deep","compact-leaf","pickle-demand"):
        v = Counter()
        with gzip.open(D/"outputs"/f"{arm}-{period}d-queries.csv.gz","rt") as f:
            for r in csv.DictReader(f):
                if r["caller"] != VALIDATOR:
                    continue
                amount = int(r["request_B"])+int(r["reply_B"])
                for g in ("all",r["type"]):
                    v[g+"_queries"] += 1
                    v[g+"_bytes"] += amount
        stats[arm] = v
    for g in ("all","switch"):
        d,l,p = (stats[a][g+"_bytes"] for a in stats)
        assert len({v[g+"_queries"] for v in stats.values()}) == 1
        result.append((period,g,stats["compact-leaf"][g+"_queries"],d,l,p,l-d,p-d))
with (D/"service.csv").open("w",newline="") as f:
    w=csv.writer(f)
    w.writerow(("reset_days","scope","queries","deep_B","leaf_B","pickle_B","leaf_minus_deep_B","pickle_minus_deep_B"))
    w.writerows(result)
