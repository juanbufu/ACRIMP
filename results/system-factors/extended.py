"""Reuse the month ledger and unchanged archived code for supplementary 4-KiB controls."""
import argparse
import json
import sys
from pathlib import Path
from unittest.mock import patch

D=Path(__file__).resolve().parent
sys.path[:0]=[str(D.parents[1]),str(D.parent/'cache-lifetime')]
import replay
ARMS=('compact-depth1','compact-depth2','fixed','sparse-wire','compact-cache','fresh-points','cached-points','capacity','count')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('rep',type=int);rep=p.parse_args().rep
    ini,events=replay.fresh72_replay.load_trace(replay.INPUT)
    meta=json.loads(replay.INPUT.with_suffix('.json').read_text())
    out=D/'extended-ledgers';out.mkdir(exist_ok=True)
    session=replay.engine.Session
    for t in (0,1):
        order=list(ARMS[rep*3:]+ARMS[:rep*3])
        for a in order if rep!=1 else reversed(order):
            if (out/f'{a}-{t}d-r{rep}.json').exists():continue
            with patch.object(replay,'OUT',out),patch.object(replay,'ROUTER',('capacity','count')),patch.object(replay.engine,'Session',lambda policy,limit:session(a,limit)):
                replay.run(ini,events,meta,a,t,rep)
