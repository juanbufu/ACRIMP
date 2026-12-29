"""Independent cross-check of final traffic, query ordering, and node diagnostics."""
import csv
import gzip
import hashlib
import json
from pathlib import Path

D = Path(__file__).resolve().parent
OUT = D / "outputs"
arms = ["proofcache","compact-deep","compact-leaf","compact-frontier","pickle-demand","miller-both-side","cmp-router"]
with (D/"reuse-age.csv").open() as f:
    age = {int(x["reset_days"]):x for x in csv.DictReader(f)}
manifest=json.loads((D/"data-manifest.json").read_text())
expected_root = None
for period in (0,1,3,7):
    sigs, by_arm = {}, {}
    for arm in arms+["jmt"]:
        reference = arm == "jmt"
        path = D/f"jmt-queries-{period}d.csv.gz" if reference else OUT/f"{arm}-{period}d-queries.csv.gz"
        digest = hashlib.sha256()
        digestwire = hashlib.sha256()
        total = count = 0
        with gzip.open(path,"rt") as f:
            for i,row in enumerate(csv.DictReader(f),1):
                cat=(row.get("category") or row["type"]).replace("multi-transition","multi")
                pos=row.get("ordinal") or row["seq"]
                assert int(pos)==i
                digest.update(f'{pos}/{row["block"]}/{row["day"]}/{cat}\n'.encode())
                n,m = int(row["request_B"]), int(row["reply_B"])
                total += n+m
                count += cat=="switch"
                digestwire.update(n.to_bytes(4,"big")+m.to_bytes(4,"big"))
        assert i==manifest["queries"] and count==35654
        sigs[arm] = digest.hexdigest()
        by_arm[arm] = (total, digestwire.hexdigest())
        if not reference:
            for rep in range(3):
                record=json.loads((OUT/f"{arm}-{period}d-r{rep}.json").read_text())
                s=record["stats"]["all"]
                assert total==s["request_B"]+s["reply_B"] and by_arm[arm][1]==record["wire_sha256"]
                assert record["purges"]==(29//period if period else 0) and record["peak_B"]<=1048576 and record["writes"]==manifest["write_groups"]
                expected_root=expected_root or record["roots_answers_sha256"]
                assert record["roots_answers_sha256"]==expected_root
    assert len(set(sigs.values()))==1
    assert by_arm["compact-frontier"]==by_arm["pickle-demand"]
    assert by_arm["compact-deep"][0]==int(age[period]["deep_B"])
    assert by_arm["compact-leaf"][0]==int(age[period]["leaf_B"])
    assert by_arm["proofcache"][0]-by_arm["compact-deep"][0]==manifest["queries"]
    print(f"period={period}, eight aligned ledgers, three matching in-house rounds; accounting verified")
