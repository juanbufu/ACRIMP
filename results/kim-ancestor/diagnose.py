"""Count actual checkpoint anchors and side descents, outside the timing batch."""
import csv
import json
from collections import Counter, defaultdict
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay import ARMS, DIR, OLD, codec, fresh72_replay, monthly


def diagnose(arm, mapping, events, manifest, out):
    ref = json.loads((DIR/'outputs/pair-1'/f'{arm}.json').read_text())
    counts = defaultdict(Counter)
    history = {}

    def observed(arm,s,who,row,state,book,pub):
        rec,size = codec.exchange(arm,s,who,row,state)
        old = history.get(who)
        history[who] = row.q
        switch = (old is not None and len(old) == len(row.q) == 1 and old != row.q)
        service = who.hex() == '00000000fc700472606ed4fa22623acf62c60553'
        scopes = ['all'] + (['switch'] if switch else []) + (['service'] if service else []) + (['service-switch'] if service and switch else [])
        for k in scopes:
            counts[k].update(queries=1,anchor_stops=rec['anchor_hits'], side_replacements=rec['side_descents'],
                             queries_with_anchor=int(rec['anchor_hits']>0),queries_with_side_replacement=int(rec['side_descents']>0))
        return rec,size

    with patch.object(monthly,'OUT',out), patch.object(monthly.common,'setup',lambda arm,pub: codec.setup(arm)), patch.object(monthly.common,'exchange',observed):
        monthly.run(mapping,events,manifest,arm,1,1)
    diag=json.loads((out/f'{arm}-1d-r1.json').read_text())
    assert diag['wire_sha256']==ref['wire_sha256'] and diag['roots_answers_sha256']==ref['roots_answers_sha256']
    return [dict(arm=arm,scope=k,**v) for k,v in counts.items()]


if __name__ == '__main__':
    manifest=json.loads((OLD/'data-manifest.json').read_text())
    with monthly.INPUT.open('rb') as f: assert file_digest(f,'sha256').hexdigest()==manifest['input_sha256']
    m,e=fresh72_replay.load_trace(monthly.INPUT)
    with TemporaryDirectory() as tmp:
        rows=[r for arm in ARMS for r in diagnose(arm,m,e,manifest,Path(tmp))]
    with (DIR/'diagnostics.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
