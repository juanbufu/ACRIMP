"""Negative control: discard all proof/client/sender history before every request."""
from collections import Counter
from hashlib import sha256, file_digest
from pathlib import Path
import json

from screening.binding_workloads import fresh72_replay as fresh, hybrid_farcaster4k as common, page4k_index as ix
from screening.daily_binding import replay as r

out = Path(__file__).resolve().parent
trace = r.ROOT/'work/cache-lifetime/inputs.tsv'
manifest = json.loads((out/'data-manifest.json').read_text())
with trace.open('rb') as f:
    assert file_digest(f,'sha256').hexdigest() == manifest['input_sha256']
initial, events = fresh.load_trace(trace)
arms = ('compact-deep','compact-leaf','compact-frontier')
total = {arm:Counter() for arm in arms}
wire = {arm:sha256() for arm in arms}
diff = {arm:Counter() for arm in arms[1:]}
roots = sha256()
state = ix.Index(initial)
queries = writes = 0
with ix.codec():
    for row, who, edits in events:
        if edits:
            state.update(edits)
            writes += 1
            continue
        queries += 1
        sizes = []
        for arm in arms:
            session = common.setup(arm,None)
            rec,peak = common.exchange(arm,session,who,row,state,None,None)
            state.sender = None
            assert peak <= r.LIMIT
            req,reply = rec['request_B'],rec['reply_B']
            sizes.append((req,reply))
            wire[arm].update(req.to_bytes(4,'big') + reply.to_bytes(4,'big'))
            total[arm].update(request_B=req,reply_B=reply,wire_B=req+reply)
        for arm,size in zip(arms[1:],sizes[1:]):
            if size==sizes[0]:
                diff[arm]['equal_request_and_reply_sizes']+=1
            else:
                diff[arm]['different_request_or_reply_size']+=1
                diff[arm]['saved_B_vs_deep']+=sum(size)-sum(sizes[0])
        roots.update(row.version()+state.root+b''.join(v.to_bytes(32,'big') for v in row.truth))
assert (queries,writes)==(manifest['queries'],manifest['write_groups'])
ref=json.loads((out/'outputs/compact-deep-0d-r0.json').read_text())
assert roots.hexdigest()==ref['roots_answers_sha256']
report=dict(queries=queries,writes=writes,initial_members=len(initial),input_sha256=manifest['input_sha256'],roots_answers_sha256=roots.hexdigest(),traffic=total,paired_per_query_vs_deep=diff,per_query_size_sha256={arm:h.hexdigest() for arm,h in wire.items()})
(out/'cold-control.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
