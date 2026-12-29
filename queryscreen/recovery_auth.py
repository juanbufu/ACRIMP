"""Source-anchored recovery screen. No trusted per-query answer or result digest."""
import base64
import gzip
import hashlib

from acrimp.core import MerkleTree, decode_response, make_response, verify_response
from queryscreen.recovery import encode
from queryscreen.roster_wire import MODES, apply_patch, encode_patch


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def address_hash(values):
    return sha(b''.join(bytes.fromhex(a[2:]) for a in sorted(values)))


def pack(value):
    return gzip.compress(encode(value), mtime=0)


def b64(raw):
    return base64.b64encode(raw).decode()


def leaf(addr, bucket):
    return bytes.fromhex(addr[2:]) + bytes.fromhex(sha(encode(bucket)))


def differences(old, new):
    return sorted(new - old), sorted(old - new)


def collapse(history):
    added, removed = set(), set()
    for ins, outs in history:
        for address in ins:
            if address in removed:
                removed.remove(address)
            else:
                added.add(address)
        for address in outs:
            if address in added:
                added.remove(address)
            else:
                removed.add(address)
    return sorted(added), sorted(removed)


def message(method, a, b, lists, logs, anchors, directory, buckets, tree, cold=False):
    old = set() if cold else lists[a]
    current = lists[b]
    if method == 'full_list_cached':
        payload = sorted(current)
    elif method in MODES:
        payload = b64(encode_patch(old,current,method))
    elif method == 'batched_patches':
        payload = logs[a:b]
    elif method == 'endpoint_delta':
        payload = [differences(old, current)]
    else:
        payload = [collapse(logs[a:b])]
    need = sorted((current - old) & directory.keys())
    targets = [directory[k] for k in need]
    proof = b64(make_response(tree, targets, {})) if targets else ''
    obj = {'from': a, 'anchor': anchors[b], 'method': ('binary_delta' if method in MODES else 'patches' if method != 'full_list_cached' else method), 'list': payload,
           'buckets': {k: buckets[k] for k in need}, 'proof': proof}
    if cold:
        obj['directory'] = list(directory)
    return obj


def accept(obj, expected, source, old_version, old_list, old_cache, directory=None):
    # source, target anchor, old source-bound cache come through authenticated channels/state.
    if obj['from'] != old_version or obj['anchor'] != expected or expected['source'] != sha(encode(source)):
        raise ValueError('wrong version, source, or predicate')
    if old_version == -1:
        if old_cache:
            raise ValueError('unexpected initial cache')
        cached_buckets = {}
    else:
        if old_cache['source'] != expected['source'] or old_cache['version'] != old_version:
            raise ValueError('cached evidence belongs to another scope or base version')
        cached_buckets = old_cache['buckets']
    if directory is None:
        keys = obj['directory']
        if keys != sorted(set(keys)) or len(keys) != source['count'] or address_hash(keys) != source['directory_hash']:
            raise ValueError('false directory')
        directory = {k: i for i, k in enumerate(keys)}
    if obj['method'] == 'full_list_cached':
        selected = set(obj['list'])
    elif obj['method'] == 'binary_delta':
        selected = apply_patch(old_list, base64.b64decode(obj['list'],validate=True))
    else:
        selected = set(old_list)
        for adds, drops in obj['list']:
            selected.difference_update(drops)
            selected.update(adds)
    if address_hash(selected) != expected['list_digest']:
        raise ValueError('wrong target list')
    need = sorted((selected & directory.keys()) - cached_buckets.keys())
    if set(need) != set(obj['buckets']):
        raise ValueError('missing or extraneous complete bucket')
    if need:
        proof = base64.b64decode(obj['proof'], validate=True)
        ids = [directory[k] for k in need]
        verify_response(proof, source['base'], bytes.fromhex(source['root']), 0, ids, {})
        records = decode_response(proof)[2]
        for k in need:
            if records[directory[k]] != leaf(k, obj['buckets'][k]):
                raise ValueError('bucket content failed authentication')
    elif obj['proof']:
        raise ValueError('unexpected proof')
    # The server infers the verified cache from the prior roster. Evict removed buckets at each transition.
    cache = {k: bucket for k, bucket in cached_buckets.items() if k in selected} | obj['buckets']
    result = {key: row for bucket in cache.values() for key, row in bucket.items()}
    return selected, {'source':expected['source'],'version':expected['version'],'buckets':cache}, directory, result
