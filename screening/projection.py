"""Bounded authenticated projection screening; existing layouts, not a novelty claim."""
import csv
import hashlib
import json
from pathlib import Path
import random
import statistics
import struct
import time
import zlib

from acrimp.core import MerkleTree, make_response, verify_response, decode_response
try:
    import zstandard
except ImportError:
    zstandard = None

FIELDS = ('address', 'lpTokens', 'hopUserTokens', 'earlyMultiplier', 'volumeMultiplier', 'totalTokens')
LAYOUTS = {'row': [FIELDS], 'columns': [(f,) for f in FIELDS],
           'grouped': [('address', 'totalTokens'), FIELDS[1:5]], 'selective': [FIELDS]}
U32 = struct.Struct('>I')


def js(value):
    return json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode()


def pack(parts):
    return U32.pack(len(parts)) + b''.join(U32.pack(len(p)) + p for p in parts)


def unpack(blob):
    if len(blob) < 4:
        raise ValueError('truncated envelope')
    count, offset, parts = U32.unpack_from(blob)[0], 4, []
    if count > (len(blob) - 4) // 4:
        raise ValueError('invalid part count')
    for _ in range(count):
        if offset + 4 > len(blob):
            raise ValueError('truncated part length')
        size = U32.unpack_from(blob, offset)[0]
        offset += 4
        if size > len(blob) - offset:
            raise ValueError('truncated part')
        parts.append(blob[offset:offset + size])
        offset += size
    if offset != len(blob):
        raise ValueError('trailing bytes')
    return parts


class Projection:
    def __init__(self, rows, layout):
        self.layout = layout
        self.rows = [dict(row) for row in rows]
        self.groups = LAYOUTS[layout]
        self.inner = [MerkleTree([js(r[f]) for f in FIELDS]) for r in rows] if layout == 'selective' else []
        self.trees = ([MerkleTree([struct.pack('>Q', t.version) + t.root for t in self.inner])] if self.inner else
                      [MerkleTree([js([r[f] for f in fields]) for r in rows]) for fields in self.groups])
        self.top = MerkleTree([self.descriptor(i) for i in range(len(self.groups))])

    def descriptor(self, i):
        tree = self.trees[i]
        return js({'layout': self.layout, 'schema': FIELDS, 'group': i, 'fields': self.groups[i],
                   'rows': len(self.rows), 'base': tree.base, 'version': tree.version, 'root': tree.root.hex()})

    def answer(self, targets, fields):
        groups = [i for i, group in enumerate(self.groups) if set(group) & set(fields)]
        parts = [make_response(self.top, groups, {})] + [make_response(self.trees[i], targets, {}) for i in groups]
        if self.inner:
            selected = [FIELDS.index(f) for f in fields]
            for i in targets:
                inner_response = make_response(self.inner[i], selected, {})
                # Parent already authenticates the inner root/version; omit duplicate header.
                parts.append(inner_response[48:])
        return pack(parts)

    def update(self, changes):
        for index, patch in changes.items():
            self.rows[index].update(patch)
        changed = 0
        if self.inner:
            for index, patch in changes.items():
                changed += len(self.inner[index].update({FIELDS.index(f): js(v) for f, v in patch.items()}))
            changed += len(self.trees[0].update({i: struct.pack('>Q', self.inner[i].version) + self.inner[i].root for i in changes}))
        for i, group in enumerate(self.groups if not self.inner else []):
            changed += len(self.trees[i].update({index: js([self.rows[index][f] for f in group])
                                                for index in changes if set(changes[index]) & set(group)}))
        changed += len(self.top.update({i: self.descriptor(i) for i in range(len(self.groups))}))
        return changed


def verify(blob, root, version, layout, row_count, targets, fields):
    if not fields or not set(fields) <= set(FIELDS) or len(set(fields)) != len(fields):
        raise ValueError('invalid projection')
    groups = [i for i, group in enumerate(LAYOUTS[layout]) if set(group) & set(fields)]
    parts = unpack(blob)
    if len(parts) != len(groups) + 1 + (len(targets) if layout == 'selective' else 0):
        raise ValueError('missing group')
    top_base = 1 << (len(LAYOUTS[layout]) - 1).bit_length()
    verify_response(parts[0], top_base, root, version, groups, {})
    descriptors = decode_response(parts[0])[2]
    result = {i: {} for i in targets}
    for g, part in zip(groups, parts[1:]):
        descriptor = json.loads(descriptors[g])
        expected = {'layout': layout, 'schema': list(FIELDS), 'group': g,
                    'fields': list(LAYOUTS[layout][g]), 'rows': row_count,
                    'base': 1 << (row_count - 1).bit_length()}
        if any(descriptor.get(k) != v for k, v in expected.items()):
            raise ValueError('wrong schema or layout')
        verify_response(part, descriptor['base'], bytes.fromhex(descriptor['root']),
                        descriptor['version'], targets, {})
        records = decode_response(part)[2]
        for target_offset, (i, raw) in enumerate(records.items()):
            if layout == 'selective':
                if len(raw) != 40:
                    raise ValueError('wrong inner root descriptor')
                selected = [FIELDS.index(f) for f in fields]
                compact_inner = parts[2 + target_offset]
                if len(compact_inner) < 4:
                    raise ValueError('truncated inner proof')
                inner_part = struct.pack('>4sQ32sI', b'PC01', struct.unpack('>Q', raw[:8])[0], raw[8:], len(selected)) + compact_inner
                verify_response(inner_part, 8, raw[8:], struct.unpack('>Q', raw[:8])[0], selected, {})
                inner_records = decode_response(inner_part)[2]
                result[i] = {f: json.loads(inner_records[FIELDS.index(f)]) for f in fields}
                continue
            values = json.loads(raw)
            if not isinstance(values, list) or len(values) != len(expected['fields']):
                raise ValueError('wrong field count')
            result[i].update({f: v for f, v in zip(expected['fields'], values) if f in fields})
    if any(set(row) != set(fields) for row in result.values()):
        raise ValueError('incomplete requested fields')
    return result


def encode(blob, codec):
    if codec == 'raw':
        return blob
    if codec == 'zlib':
        return zlib.compress(blob, 6)
    return zstandard.ZstdCompressor(level=3).compress(blob)


def decode(blob, codec):
    if codec == 'raw':
        return blob
    if codec == 'zlib':
        return zlib.decompress(blob)
    return zstandard.ZstdDecompressor().decompress(blob)


def main():
    root = Path(__file__).resolve().parents[1]
    data = root / 'data/raw/hop-finalDistribution.csv'
    manifest = json.loads((root / 'data/manifest.json').read_text())
    if hashlib.sha256(data.read_bytes()).hexdigest() != manifest['sha256']:
        raise ValueError('input hash mismatch')
    with data.open() as f:
        all_rows = list(csv.DictReader(f))
    codecs = ['raw', 'zlib'] + (['zstd'] if zstandard else [])
    result, construction = [], []
    # Stable independent row sampling; within-sample locality is experimental.
    for n in (4096, 16384):
        rows = random.Random(331).sample(all_rows, n)
        systems = {}
        for layout in LAYOUTS:
            start = time.perf_counter_ns()
            system = Projection(rows, layout)
            build_ms = (time.perf_counter_ns() - start) / 1e6
            systems[layout] = system
            construction.append({'n': n, 'layout': layout, 'build_ms': build_ms,
                                 'hash_array_bytes': sum(len(t._hashes) for t in system.trees + system.inner) + len(system.top._hashes),
                                 'serialized_records_bytes': sum(sum(map(len, t.records)) for t in system.trees + system.inner) + sum(map(len, system.top.records))})
        for seed in (17, 29, 43):
            for shape in ('random', 'clustered'):
                for batch in (1, 16, 64):
                    rng = random.Random(seed + batch)
                    start_index = rng.randrange(n - batch + 1)
                    targets = sorted(rng.sample(range(n), batch)) if shape == 'random' else list(range(start_index, start_index + batch))
                    for projection, fields in [('narrow', ('address', 'totalTokens')), ('full', FIELDS)]:
                        for layout, system in systems.items():
                            for codec in codecs:
                                times, enc_times, dec_times = [], [], []
                                for repeat in range(3):
                                    begin = time.perf_counter_ns()
                                    request = js({'rows': targets, 'fields': fields, 'layout': layout,
                                                  'root': system.top.root.hex(), 'version': system.top.version})
                                    blob = system.answer(targets, fields)
                                    enc_start = time.perf_counter_ns()
                                    wire = encode(blob, codec)
                                    enc_end = time.perf_counter_ns()
                                    decoded = decode(wire, codec)
                                    dec_end = time.perf_counter_ns()
                                    got = verify(decoded, system.top.root, system.top.version, layout, n, targets, fields)
                                    elapsed = (time.perf_counter_ns() - begin) / 1e6
                                    assert got == {i: {f: rows[i][f] for f in fields} for i in targets}
                                    times.append(elapsed)
                                    enc_times.append((enc_end - enc_start) / 1e6)
                                    dec_times.append((dec_end - enc_end) / 1e6)
                                result.append({'n': n, 'seed': seed, 'shape': shape, 'batch': batch, 'projection': projection,
                                               'layout': layout, 'codec': codec, 'request_bytes': len(request) + 4,
                                               'response_bytes': len(wire) + 4, 'total_bytes': len(request) + len(wire) + 8,
                                               'uncompressed_response_bytes': len(blob) + 4,
                                               'encode_ms': statistics.median(enc_times), 'decode_ms': statistics.median(dec_times),
                                               'end_to_end_cpu_ms': statistics.median(times)})
        # Same artificial reward edits for every layout. Publisher-side only.
        changes = {i: {'hopUserTokens': str(int(rows[i]['hopUserTokens']) + 1),
                       'totalTokens': str(int(rows[i]['totalTokens']) + 1)} for i in random.Random(99).sample(range(n), 16)}
        for item in construction[-len(LAYOUTS):]:
            system = systems[item['layout']]
            start = time.perf_counter_ns()
            item['update_changed_nodes'] = system.update(changes)
            item['update_ms'] = (time.perf_counter_ns() - start) / 1e6
            sample = sorted(changes)
            got = verify(system.answer(sample, FIELDS), system.top.root, system.top.version, item['layout'], n, sample, FIELDS)
            assert all(got[i]['totalTokens'] == changes[i]['totalTokens'] for i in sample)
    output = root / 'results/screening-projection'
    output.mkdir(exist_ok=True, parents=True)
    for name, values in [('queries', result), ('construction', construction)]:
        with (output / (name + '.csv')).open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(values[0]))
            writer.writeheader()
            writer.writerows(values)
    (output / 'metadata.json').write_text(json.dumps({'input_sha256': manifest['sha256'], 'real_rows_available': len(all_rows),
                  'sample_sizes': [4096, 16384], 'seeds': [17, 29, 43], 'codecs': codecs,
                  'query_rows': len(result), 'cpu_repeats': 3, 'grouping': LAYOUTS,
                  'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  'root_model': 'Trusted publisher provides one root/version per layout; not original Hop roots; no blockchain RPC/gas measured',
                  'workload': 'Synthetic random/clustered row selectors and 16 reward updates; not observed production traffic'}, indent=2) + '\n')
    print(json.dumps({'query_rows': len(result), 'output': str(output)}))


if __name__ == '__main__':
    main()
