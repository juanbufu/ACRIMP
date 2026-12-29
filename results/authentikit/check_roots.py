"""Independent author-root/trace oracle. Not called by either timed proof path."""
import json
from hashlib import file_digest, sha256
from pathlib import Path

from screening.binding_workloads import fresh72_replay, page4k_index

HERE = Path(__file__).resolve().parent
TRACE = HERE.parents[1] / 'work/cache-lifetime/inputs.tsv'


def digest(data):
    return sha256(data).digest()


def oracle():
    manifest = json.loads((HERE.parent / 'cache-lifetime/data-manifest.json').read_text())
    with TRACE.open('rb') as f:
        assert file_digest(f, 'sha256').hexdigest() == manifest['input_sha256']
    mapping, events = fresh72_replay.load_trace(TRACE)
    state = page4k_index.Index(mapping)
    # Upstream src/basic: sum string (pair auth auth); auth strings are 32 bytes.
    tree = [b''] * 256 + [digest(b'L_s_' + state.shard_root(i)) for i in range(256)]

    def rebuild(i):
        tree[i] = digest(b'R_34_s_' + tree[2*i] + b's_' + tree[2*i+1])

    for i in range(255, 0, -1):
        rebuild(i)
    initial = tree[1].hex()
    oracle_hash, truth = sha256(), sha256()
    queries = updates = 0
    for row, _, edits in events:
        if edits:
            updates += 1
            state.update(edits)
            for i in {key[0] for key, _ in edits}:
                tree[256+i] = digest(b'L_s_' + state.shard_root(i))
                parent = (256+i)//2
                while parent:
                    rebuild(parent)
                    parent //= 2
            for key, value in edits:
                if value:
                    mapping[key] = value
                else:
                    del mapping[key]
            continue
        queries += 1
        assert tuple(mapping.get(key, 0) for key in row.q) == row.truth
        truth.update(row.version() + bytes([len(row.q)]))
        for key, value in zip(row.q, row.truth, strict=True):
            truth.update(key + value.to_bytes(8, 'big'))
        oracle_hash.update(row.version() + tree[1] + b''.join(v.to_bytes(32,'big') for v in row.truth))
    assert (queries, updates, truth.hexdigest()) == (manifest['queries'], manifest['write_groups'], manifest['read_answers_sha256'])
    return dict(input_sha256=manifest['input_sha256'], queries=queries, updates=updates,
                initial_native_root=initial, final_native_root=tree[1].hex(),
                native_roots_answers_sha256=oracle_hash.hexdigest(), read_answers_sha256=truth.hexdigest())


if __name__ == '__main__':
    print(json.dumps(oracle(), indent=2))
