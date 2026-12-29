"""Measured local client/server benchmark; socketpair timings are not Internet latency."""
import argparse
from collections import deque
import gzip
import hashlib
import json
from pathlib import Path
import platform
import resource
import socket
import struct
import sys
import threading
from time import perf_counter_ns, process_time_ns

from .core import (AuthenticatedCache, MerkleTree, decode_response, full_cache, load_records,
                   make_response, verify_response)
from .policies import select_cache

_U32 = struct.Struct('>I')
_UPDATE = struct.Struct('>Q32sI')
_FULL_INIT = struct.Struct('>4sQ32sII')
METHODS = ('compact', 'working_set', 'lru', 'greedy', 'two_swap', 'joint', 'full_leaves', 'full_tree', 'canopy')


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def _branch(left, right):
    return hashlib.sha256(b'\x01' + left + right).digest()


def increase_reward(record):
    value = json.loads(record)
    for field in ('hopUserTokens', 'totalTokens'):
        value[field] = str(int(value[field]) + 1)
    return _json(value)


def _read(sock, count):
    result = bytearray()
    while len(result) < count:
        chunk = sock.recv(count - len(result))
        if not chunk:
            raise EOFError('socket closed mid-frame')
        result.extend(chunk)
    return bytes(result)


def _receive(sock):
    size = _U32.unpack(_read(sock, 4))[0]
    return _read(sock, size)


def _send(sock, payload):
    sock.sendall(_U32.pack(len(payload)) + payload)


def _deep(value):
    if isinstance(value, dict):
        return sys.getsizeof(value) + sum(_deep(k) + _deep(v) for k, v in value.items())
    if isinstance(value, (list, tuple, deque)):
        return sys.getsizeof(value) + sum(_deep(v) for v in value)
    return sys.getsizeof(value)



def cache_memory(cache):
    if not isinstance(cache, AuthenticatedCache):
        return _deep(cache)
    table_bytes = cache.backing_dict_bytes
    return (table_bytes + sum(sys.getsizeof(k) + sys.getsizeof(v) for k, v in cache.items())
            + sys.getsizeof(cache) + sys.getsizeof(cache._entries))


def validate_full(payload, base, root, version, kind, capacity=None, record_count=None):
    """Authenticate real leaf digests; padding and internal nodes are derived locally."""
    if kind in ('leaves', 'tree'):
        if len(payload) < _FULL_INIT.size:
            raise ValueError('truncated full initialization')
        magic, received_version, received_root, received_base, count = _FULL_INIT.unpack_from(payload)
        if (magic != b'PCI1' or received_version != version or received_root != root or
                received_base != base or not 1 <= count <= base or
                1 << (count - 1).bit_length() != base or
                (record_count is not None and count != record_count) or
                len(payload) != _FULL_INIT.size + 32 * count):
            raise ValueError('invalid full initialization header or length')
        nodes = {base + i: payload[_FULL_INIT.size + 32 * i:_FULL_INIT.size + 32 * (i + 1)]
                 for i in range(count)}
        padding = hashlib.sha256(b'\x02').digest()
        nodes.update((base + i, padding) for i in range(count, base))
        for pos in range(base - 1, 0, -1):
            nodes[pos] = _branch(nodes[2 * pos], nodes[2 * pos + 1])
        if nodes[1] != root:
            raise ValueError('initialization root mismatch')
        del nodes[1]
        if kind == 'leaves':
            return {pos: digest for pos, digest in nodes.items() if pos >= base}
        return nodes
    if kind != 'canopy':
        raise ValueError('unknown initialization kind')
    if len(payload) < _UPDATE.size:
        raise ValueError('truncated initialization')
    received_version, received_root, count = _UPDATE.unpack_from(payload)
    if (received_version, received_root) != (version, root) or len(payload) != _UPDATE.size + count * 36:
        raise ValueError('invalid initialization header')
    nodes = {}
    for offset in range(_UPDATE.size, len(payload), 36):
        pos = _U32.unpack_from(payload, offset)[0]
        if pos in nodes:
            raise ValueError('duplicate initialization node')
        nodes[pos] = payload[offset + 4:offset + 36]
    reconstruction_base = base
    if kind == 'canopy':
        if (count + 2) & (count + 1):
            raise ValueError('canopy is not complete levels')
        reconstruction_base = (count + 2) // 2
        if capacity is not None:
            boundary = 1
            while 4 * boundary - 2 <= capacity and 2 * boundary <= base:
                boundary *= 2
            if reconstruction_base != boundary:
                raise ValueError('canopy does not match capacity')
        if reconstruction_base > base:
            raise ValueError('canopy exceeds tree')
        expected = set(range(2, 2 * reconstruction_base))
    else:
        expected = set(range(max(2, base) if kind == 'leaves' else 2, 2 * base))
    if set(nodes) != expected:
        raise ValueError('incomplete initialization')
    if reconstruction_base == 1:
        return nodes
    derived = dict(nodes)
    for pos in range(reconstruction_base - 1, 0, -1):
        digest = _branch(derived[2 * pos], derived[2 * pos + 1])
        if pos in nodes and nodes[pos] != digest:
            raise ValueError('inconsistent initialization hierarchy')
        derived[pos] = digest
    if derived[1] != root:
        raise ValueError('initialization root mismatch')
    return nodes


def verify_update(payload, base, old_root, old_version, targets, cache,
                  expected_new_root, expected_new_version, full=False):
    if len(payload) < 4:
        raise ValueError('truncated update')
    size = _U32.unpack_from(payload)[0]
    witness = payload[4:4 + size]
    # Empty-cache witness intentionally supplies a complete old-root path even
    # when a cached target leaf could otherwise suppress its sibling witness.
    known = verify_response(witness, base, old_root, old_version, targets, cache if full else {})
    derived = {}

    def old_node(pos):
        if pos in known:
            return known[pos]
        if pos in derived:
            return derived[pos]
        if pos >= base:
            raise ValueError("missing authenticated update sibling")
        derived[pos] = _branch(old_node(2 * pos), old_node(2 * pos + 1))
        return derived[pos]
    _, _, old_records, _ = decode_response(witness)
    offset = 4 + size
    if offset + _UPDATE.size > len(payload):
        raise ValueError('truncated update header')
    version, root, count = _UPDATE.unpack_from(payload, offset)
    offset += _UPDATE.size
    if (root != expected_new_root or version != expected_new_version or
            version != old_version + 1 or count != len(targets)):
        raise ValueError('invalid update version or count')
    changed = {}
    for target in targets:
        if offset + 8 > len(payload):
            raise ValueError('truncated update record')
        index, length = struct.unpack_from('>II', payload, offset)
        offset += 8
        record = payload[offset:offset + length]
        offset += length
        if index != target or record != increase_reward(old_records[target]):
            raise ValueError('invalid synthetic reward delta')
        changed[base + target] = hashlib.sha256(b'\x00' + record).digest()
    if offset != len(payload):
        raise ValueError('extra or truncated update data')
    pending = {pos // 2 for pos in changed if pos > 1}
    while pending:
        following = set()
        for pos in pending:
            left, right = 2 * pos, 2 * pos + 1
            changed[pos] = _branch(changed[left] if left in changed else old_node(left), changed[right] if right in changed else old_node(right))
            if pos > 1:
                following.add(pos // 2)
        pending = following
    if changed.get(1) != root:
        raise ValueError('update root mismatch')
    # Complete authenticated delta proves all other subtree positions unchanged.
    if isinstance(cache, AuthenticatedCache):
        writes = cache.advance_verified(changed, root, version)
        return root, version, cache, writes
    refreshed = {pos: changed.get(pos, digest) for pos, digest in cache.items()}
    return root, version, refreshed, len(set(cache) & set(changed))


class Loopback:
    def __init__(self, tree, compression):
        self.tree = tree
        if compression == 'zstd':
            import zstandard
            self.compress = zstandard.ZstdCompressor().compress
            self.decompress = zstandard.ZstdDecompressor().decompress
        elif compression == 'gzip':
            self.compress = lambda data: gzip.compress(data, mtime=0)
            self.decompress = gzip.decompress
        else:
            self.compress = self.decompress = lambda data: data
        self.client, self.server = socket.socketpair()
        self.metrics = []
        self.server_cache = AuthenticatedCache(tree.base, tree.root, tree.version, {})
        self.failure = None
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        try:
            while True:
                request_payload = _receive(self.server)
                decode_start = perf_counter_ns()
                request = json.loads(request_payload)
                request_decode_ns = perf_counter_ns() - decode_start
                start = perf_counter_ns()
                operation = request['operation']
                if request.get('version', self.tree.version) != self.tree.version:
                    raise ValueError('request version mismatch')
                if operation == 'init':
                    if request['kind'] == 'canopy':
                        boundary = 1
                        while 4 * boundary - 2 <= request['capacity'] and 2 * boundary <= self.tree.base:
                            boundary *= 2
                        nodes = {pos: self.tree.node(pos) for pos in range(2, 2 * boundary)}
                        payload = _UPDATE.pack(self.tree.version, self.tree.root, len(nodes))
                        payload += b''.join(_U32.pack(pos) + digest for pos, digest in nodes.items())
                    else:
                        nodes = full_cache(self.tree, request['kind'])
                        payload = _FULL_INIT.pack(b'PCI1', self.tree.version, self.tree.root,
                                                  self.tree.base, len(self.tree.records))
                        payload += b''.join(self.tree.node(self.tree.base + i)
                                            for i in range(len(self.tree.records)))
                    self.server_cache = AuthenticatedCache(self.tree.base, self.tree.root, self.tree.version, nodes)
                elif operation == 'update':
                    targets = request['targets']
                    witness = make_response(self.tree, targets, self.server_cache if request.get('full') else {})
                    changes = {i: increase_reward(self.tree.records[i]) for i in targets}
                    changed_positions = self.tree.update(changes)
                    self.server_cache.advance_verified(
                        {pos: self.tree.node(pos) for pos in changed_positions}, self.tree.root, self.tree.version)
                    payload = _U32.pack(len(witness)) + witness
                    payload += _UPDATE.pack(self.tree.version, self.tree.root, len(changes))
                    payload += b''.join(struct.pack('>II', i, len(record)) + record for i, record in changes.items())
                else:
                    if request.get('admit') or request.get('evict'):
                        cache = dict(self.server_cache)
                        for pos in request.get('evict', []):
                            del cache[pos]
                        for pos in request.get('admit', []):
                            cache[pos] = self.tree.node(pos)
                        self.server_cache = AuthenticatedCache(self.tree.base, self.tree.root, self.tree.version, cache)
                    payload = make_response(self.tree, request['targets'], self.server_cache)
                server_ns = perf_counter_ns() - start
                start = perf_counter_ns()
                encoded = self.compress(payload)
                compression_ns = perf_counter_ns() - start
                self.metrics.append({'server_request_decode_ns': request_decode_ns, 'server_proof_encode_ns': server_ns, 'compression_ns': compression_ns,
                                     'response_uncompressed_bytes': len(payload)})
                _send(self.server, encoded)
        except EOFError:
            pass
        except BaseException as error:
            self.failure = error
        finally:
            self.server.close()

    def exchange(self, request):
        start = perf_counter_ns()
        encoded = _json(request)
        encode_ns = perf_counter_ns() - start
        start = perf_counter_ns()
        _send(self.client, encoded)
        received = _receive(self.client)
        transport_ns = perf_counter_ns() - start
        start = perf_counter_ns()
        payload = self.decompress(received)
        decode_ns = perf_counter_ns() - start
        metrics = dict(self.metrics[-1], request_encode_ns=encode_ns, socket_roundtrip_ns=transport_ns,
                       decompress_ns=decode_ns, request_wire_bytes=4 + len(encoded),
                       response_wire_bytes=4 + len(received))
        metrics['wire_bytes'] = metrics['request_wire_bytes'] + metrics['response_wire_bytes']
        return payload, metrics

    def close(self):
        self.client.close()
        self.thread.join()
        if self.failure:
            raise self.failure


def run_benchmark(data, trace, method='compact', capacity=64, pool_size=10,
                  history_batches=4, plan_every=8, compression='none', batch_log=None):
    if method not in METHODS or capacity < 0 or pool_size < 0 or history_batches < 1 or plan_every < 1:
        raise ValueError('invalid benchmark configuration')
    process_start = process_time_ns()
    start = perf_counter_ns()
    with open(data, 'rb') as handle:
        data_sha256 = hashlib.file_digest(handle, 'sha256').hexdigest()
    if trace.get('input_sha256', data_sha256) != data_sha256:
        raise ValueError('trace dataset hash mismatch')
    records = load_records(data)
    if trace.get('record_count', len(records)) != len(records):
        raise ValueError('trace record count mismatch')
    tree = MerkleTree(records)
    load_tree_ns = perf_counter_ns() - start
    del records
    batches = trace['batches']
    updates = trace.get('updates', {})
    for targets in list(batches) + list(updates.values()):
        if not isinstance(targets, list) or len(set(targets)) != len(targets) or any(type(i) is not int or not 0 <= i < len(tree.records) for i in targets):
            raise ValueError('invalid trace targets')
    if any(not str(key).isdigit() or not 0 <= int(key) < len(batches) or not targets for key, targets in updates.items()):
        raise ValueError('invalid update schedule')
    root, version = tree.root, tree.version
    initial_root = root.hex()
    cache, recent = AuthenticatedCache(tree.base, root, version, {}), []
    history = deque(maxlen=history_batches)
    transport = Loopback(tree, compression)
    logs, update_logs = [], []
    initialization = {'wire_bytes': 0, 'wall_ns': 0, 'verification_ns': 0}
    cache_deep_bytes = cache_memory(cache)
    start_run = perf_counter_ns()
    try:
        if method.startswith('full_') or method == 'canopy':
            start = perf_counter_ns()
            kind = 'canopy' if method == 'canopy' else ('leaves' if method == 'full_leaves' else 'tree')
            payload, initialization = transport.exchange({'operation': 'init', 'kind': kind, 'capacity': capacity})
            verify_start = perf_counter_ns()
            cache = AuthenticatedCache(tree.base, root, version, validate_full(payload, tree.base, root, version, kind, capacity, len(tree.records)))
            cache_deep_bytes = cache_memory(cache)
            initialization['verification_ns'] = perf_counter_ns() - verify_start
            initialization['wall_ns'] = perf_counter_ns() - start
            del payload
        pending_admit, pending_evict = [], []
        for number, targets in enumerate(batches):
            if str(number) in updates:
                start = perf_counter_ns()
                changed_targets = updates[str(number)]
                payload, info = transport.exchange({'operation': 'update', 'targets': changed_targets, 'full': method.startswith('full_'), 'version': version})
                verify_start = perf_counter_ns()
                root, version, cache, writes = verify_update(payload, tree.base, root, version, changed_targets, cache, tree.root, tree.version, full=method.startswith('full_'))
                if not isinstance(cache, AuthenticatedCache):
                    cache = AuthenticatedCache(tree.base, root, version, cache)
                info.update(verification_maintenance_ns=perf_counter_ns() - verify_start,
                            refreshed_cache_entries=writes, wall_ns=perf_counter_ns() - start, batch=number)
                update_logs.append(info)
                del payload
            start = perf_counter_ns()
            payload, info = transport.exchange({'operation': 'query', 'targets': targets, 'admit': pending_admit, 'evict': pending_evict, 'version': version})
            verify_start = perf_counter_ns()
            authenticated = verify_response(payload, tree.base, root, version, targets, cache)
            info['verification_decode_ns'] = perf_counter_ns() - verify_start
            info['proof_hashes'] = len(decode_response(payload)[3])
            info['proof_bytes'] = 36 * info['proof_hashes']
            del payload
            pending_admit, pending_evict = [], []
            maintenance_start = perf_counter_ns()
            history.append(list(targets))
            # Retain topology/recency only, bounded by the current authenticated
            # set. No digest survives eviction in a hidden history stash.
            seen = set()
            if method in ('lru', 'greedy', 'two_swap', 'joint'):
                seen = set(authenticated) - {1}
                recent = [pos for pos in recent if pos in seen]
                for target in targets:
                    pos = tree.base + target
                    while pos > 1:
                        for node in (pos, pos ^ 1):
                            if node in seen:
                                if node in recent:
                                    recent.remove(node)
                                recent.append(node)
                        pos //= 2
            info['metadata_maintenance_ns'] = perf_counter_ns() - maintenance_start
            info['planning_ns'] = info['cache_admission_ns'] = 0
            info['admitted'] = info['evicted'] = 0
            if method in ('lru', 'greedy', 'two_swap', 'joint') and (number + 1) % plan_every == 0 and number + 1 < len(batches):
                planning_start = perf_counter_ns()
                selected, policy = select_cache(method, tree.base, capacity, set(cache), seen,
                                                list(history), recent, pool_size)
                info['planning_ns'] = perf_counter_ns() - planning_start
                admission_start = perf_counter_ns()
                info['admitted'] = len(selected - set(cache))
                info['evicted'] = len(set(cache) - selected)
                pending_admit = sorted(selected - set(cache))
                pending_evict = sorted(set(cache) - selected)
                cache = AuthenticatedCache(tree.base, root, version, {pos: authenticated[pos] for pos in selected})
                recent = [pos for pos in recent if pos in selected]
                cache_deep_bytes = cache_memory(cache)
                info['cache_admission_ns'] = perf_counter_ns() - admission_start
                info['policy'] = policy
            if method == 'working_set' and isinstance(authenticated, dict):
                admission_start = perf_counter_ns()
                # Unbounded causal dictionary: never preloads future requested nodes.
                new_positions = set(authenticated) - set(cache) - {1}
                if new_positions:
                    pending_admit = sorted(new_positions)
                    cache = AuthenticatedCache(tree.base, root, version,
                                               {p: h for p, h in authenticated.items() if p != 1})
                    info['admitted'] = len(new_positions)
                    cache_deep_bytes = cache_memory(cache)
                info['cache_admission_ns'] = perf_counter_ns() - admission_start
            del authenticated
            info.update(batch=number, targets=len(targets), cache_entries=len(cache),
                        cache_resident_deep_bytes=cache_deep_bytes, metadata_deep_bytes=_deep(history) + _deep(recent),
                        wall_ns=perf_counter_ns() - start, version=version)
            logs.append(info)
    finally:
        transport.close()
    elapsed_ns = perf_counter_ns() - start_run
    totals = {}
    for info in [initialization] + logs + update_logs:
        for key, value in info.items():
            if (key.endswith('_ns') or key.endswith('_bytes')) and isinstance(value, int) and key not in ('cache_resident_deep_bytes', 'metadata_deep_bytes'):
                totals[key] = totals.get(key, 0) + value
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result = {
        'method': method, 'capacity': capacity, 'pool_size': pool_size, 'history_batches': history_batches,
        'plan_every': plan_every, 'compression': compression, 'trace': trace.get('name'), 'seed': trace.get('seed'),
        'record_count': len(tree.records), 'base': tree.base, 'batches': len(batches),
        'data_sha256': data_sha256,
        'trace_canonical_sha256': hashlib.sha256(_json(trace)).hexdigest(),
        'initial_root': initial_root, 'final_root': root.hex(), 'final_version': version,
        'load_tree_ns': load_tree_ns, 'elapsed_ns': elapsed_ns,
        'process_cpu_ns': process_time_ns() - process_start, 'totals': totals,
        'initialization': initialization, 'batch_logs': logs, 'update_logs': update_logs,
        'peak_process_rss_bytes': rss if sys.platform == 'darwin' else rss * 1024,
        'peak_process_rss_scope': 'entire process including loaded server records/tree, client, transient responses and interpreter',
        'max_cache_resident_deep_bytes': max([cache_deep_bytes] + [row['cache_resident_deep_bytes'] for row in logs]),
        'max_metadata_deep_bytes': max([0] + [row['metadata_deep_bytes'] for row in logs]),
        'full_baseline_unconstrained': method.startswith('full_') or method == 'working_set',
        'full_initialization_scope': 'contiguous real leaf hashes only; deterministic padding and all internal nodes rebuilt and authenticated locally; full_tree retains internals, full_leaves discards them',
        'canopy_scope': 'fixed complete top levels within capacity; experimental binary-tree canopy, no native Solana claim' if method == 'canopy' else None,
        'timing_scope': 'wall_ns and socket_roundtrip_ns overlap server/compression time; do not sum timing components as independent work',
        'cache_memory_scope': 'sys.getsizeof backing dict plus each resident position/hash and certified mapping wrappers; metadata separately counts bounded index history and recency; instrumentation logs excluded',
        'network_scope': 'actual framed request and compressed response bytes over local socketpair; no Internet latency',
        'update_scope': 'synthetic +1 reward deltas; bounded caches receive complete old-root witnesses; full caches derive old paths locally; cache recertification writes only authenticated changed resident positions; new roots experimentally trusted, no chain claim',
        'machine': {'platform': platform.platform(), 'python': sys.version, 'processor': platform.processor()},
    }
    if batch_log:
        Path(batch_log).parent.mkdir(parents=True, exist_ok=True)
        Path(batch_log).write_text(''.join(json.dumps(row, sort_keys=True) + '\n' for row in logs))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', required=True)
    parser.add_argument('--trace', required=True)
    parser.add_argument('--method', choices=METHODS, required=True)
    parser.add_argument('--capacity', type=int, required=True)
    parser.add_argument('--pool-size', type=int, default=10)
    parser.add_argument('--history-batches', type=int, default=4)
    parser.add_argument('--plan-every', type=int, default=8)
    parser.add_argument('--compression', choices=('none', 'gzip', 'zstd'), default='none')
    parser.add_argument('--output', required=True)
    parser.add_argument('--batch-log')
    args = parser.parse_args()
    result = run_benchmark(args.data, json.loads(Path(args.trace).read_text()), args.method, args.capacity,
                           args.pool_size, args.history_batches, args.plan_every, args.compression, args.batch_log)
    result['trace_file_sha256'] = hashlib.sha256(Path(args.trace).read_bytes()).hexdigest()
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')


if __name__ == '__main__':
    main()
