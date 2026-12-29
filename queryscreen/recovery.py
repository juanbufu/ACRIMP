"""Small recovery screen. Immutable event IDs; trusted gold-manifest oracle."""
import hashlib
import json
from collections import defaultdict


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def manifest(version, predicate, rows):
    return {'version': version, 'predicate': predicate, 'result_digest': digest(rows), 'count': len(rows)}


def coalesce(logs):
    # Events are immutable; membership remove/readd cancels without retaining old rows.
    counts = defaultdict(int)
    values = {}
    for added, removed in logs:
        for key, value in added.items():
            counts[key] += 1
            values[key] = value
        for key in removed:
            counts[key] -= 1
    assert all(-1 <= count <= 1 for count in counts.values())
    return ({key: values[key] for key, count in counts.items() if count > 0},
            sorted(key for key, count in counts.items() if count < 0))


def response(kind, payload, anchor):
    return encode({'kind': kind, 'payload': payload, 'manifest': anchor})


def apply_response(old, wire, trusted):
    obj = json.loads(wire)
    if obj['manifest'] != trusted:
        raise ValueError('Wrong externally trusted version/predicate/result anchor')
    if obj['kind'] == 'full':
        result = obj['payload']
    else:
        result = dict(old)
        patches = obj['payload'] if obj['kind'] == 'patches' else [obj['payload']]
        for added, removed in patches:
            for key in removed:
                result.pop(key, None)
            result.update(added)
    if len(result) != trusted['count'] or digest(result) != trusted['result_digest']:
        raise ValueError('Incomplete or tampered result')
    return result
