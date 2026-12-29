"""Before timing, fingerprint the protocol/code/input and record arm ordering."""
import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from hashlib import file_digest
from pathlib import Path

D=Path(__file__).resolve().parent
ROOT=D.parents[1]
sources = (
    'results/kim-ancestor/PROTOCOL.md','results/kim-ancestor/replay.py',
    'results/kim-ancestor/summarize.py','results/kim-ancestor/diagnose.py',
    'screening/binding_workloads/kim_ancestor.py','results/cache-lifetime/replay.py',
    'results/cache-lifetime/data-manifest.json','screening/binding_workloads/fresh72_replay.py',
    'screening/binding_workloads/page4k_index.py','screening/binding_workloads/adaptive_directory.py',
    'screening/daily_binding/auth.py','screening/daily_binding/replay.py',
    'screening/binding_workloads/policies.py','screening/binding_workloads/rival.py',
)
def digest(p):
    with p.open('rb') as f:
        return file_digest(f,'sha256').hexdigest()

sources_sha256={s:digest(ROOT/s) for s in sources}
input_file=ROOT/'work/cache-lifetime/inputs.tsv'
expected=json.loads((ROOT/sources[6]).read_text())['input_sha256']
assert digest(input_file)==expected
artifact=D/'freeze.json'
if artifact.exists():
    old=json.loads(artifact.read_text())
    assert old['sources_sha256']==sources_sha256 and old['input_sha256']==expected, 'source drift since freeze'
    print('Frozen source and input hashes match.')
else:
    frozen={'utc':datetime.now(timezone.utc).isoformat(), 'base_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
           'python':sys.version,'platform':platform.platform(), 'machine':platform.machine(), 'hash_seed':'0',
           'order':[['kim-ancestor','kim-ancestor-side'],['kim-ancestor-side','kim-ancestor'],['kim-ancestor','kim-ancestor-side']],
           'input_sha256':expected,'sources_sha256':sources_sha256}
    artifact.write_text(json.dumps(frozen,indent=2)+'\n')
