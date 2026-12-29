"""Reproduce one paired monthly run; protocol and paths are in PROTOCOL.md."""
import argparse
import importlib.util
import json
from hashlib import file_digest
from pathlib import Path
from unittest.mock import patch

from screening.binding_workloads import fresh72_replay, kim_ancestor as codec

DIR = Path(__file__).resolve().parent
OLD = DIR.parent / 'cache-lifetime'
spec = importlib.util.spec_from_file_location('monthly_replay', OLD / 'replay.py')
monthly = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monthly)
ARMS = ('kim-ancestor', 'kim-ancestor-side')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--rep', required=True, choices=range(3), type=int)
    rep = p.parse_args().rep
    out = DIR / 'outputs' / f'pair-{rep+1}'
    out.mkdir(parents=True, exist_ok=True)
    reference = json.loads((OLD / 'outputs/compact-frontier-1d-r0.json').read_text())
    manifest = json.loads((OLD / 'data-manifest.json').read_text())
    assert manifest == json.loads(monthly.INPUT.with_suffix('.json').read_text())
    with monthly.INPUT.open('rb') as f:
        assert file_digest(f, 'sha256').hexdigest() == manifest['input_sha256']
    mapping, events = fresh72_replay.load_trace(monthly.INPUT)
    # Bind only the arm dispatch. Data, update order, clock, labels, purge,
    # root/answer digest and byte accounting use the published monthly harness.
    with patch.object(monthly, 'OUT', out), \
         patch.object(monthly.common, 'setup', lambda arm, pub: codec.setup(arm)), \
         patch.object(monthly.common, 'exchange',
                      lambda arm,s,who,row,state,book,pub: codec.exchange(arm,s,who,row,state)):
        for arm in ARMS[::1 if rep % 2 == 0 else -1]:
            # In monthly.run, rep==0 means record the per-query ledger and does
            # not affect the protocol. Use this mode for all six runs.
            monthly.run(mapping, events, manifest, arm, 1, 0)
            path = out / f'{arm}-1d-r0.json'
            result = json.loads(path.read_text())
            for field in ('root', 'roots_answers_sha256', 'writes', 'purges', 'closed_sessions'):
                assert result[field] == reference[field], (arm, field)
            for scope, stats in reference['stats'].items():
                for field in ('queries', 'cold'):
                    assert result['stats'][scope][field] == stats[field], (arm, scope, field)
            result['rep'] = rep
            target = out / f'{arm}.json'
            target.write_text(json.dumps(result, indent=1)+'\n')
            path.unlink()


if __name__ == '__main__':
    main()
