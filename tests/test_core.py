import hashlib
import itertools
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest

from acrimp.core import (AuthenticatedCache, MerkleTree, decode_response, full_cache, load_records,
                             make_response, required_positions, verify_response)


def independent_root(records):
    base = 1 << (len(records) - 1).bit_length()
    row = [hashlib.sha256(b'\x00' + record).digest() for record in records]
    row += [hashlib.sha256(b'\x02').digest()] * (base - len(records))
    while len(row) > 1:
        row = [hashlib.sha256(b'\x01' + row[i] + row[i + 1]).digest()
               for i in range(0, len(row), 2)]
    return row[0]


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.tree = MerkleTree([str(i).encode() for i in range(8)])

    def verify(self, targets, cache=None, tree=None):
        tree = tree or self.tree
        cache = cache or {}
        payload = make_response(tree, targets, cache)
        nodes = verify_response(payload, tree.base, tree.root, tree.version, targets, cache)
        self.assertTrue(set(cache) <= set(nodes))
        for pos, digest in nodes.items():
            self.assertEqual(digest, tree.node(pos))
        return payload, nodes

    def test_toy_six_four_three(self):
        queries = [([6, 7], 2), ([1, 3, 4], 3), ([1, 2, 5], 4)]
        scores = []
        for positions in [{7, 8, 11, 12}, {7, 9, 11, 12}, {7, 9, 10, 13}]:
            cache = {p: self.tree.node(p) for p in positions}
            scores.append(sum(len(required_positions(8, q, positions)) * n for q, n in queries))
            for q, _ in queries:
                self.verify(q, cache)
        self.assertEqual(scores, [6, 4, 3])

    def test_internal_and_derived_anchors(self):
        self.assertEqual(required_positions(8, [0], {4}), {9})
        self.assertEqual(required_positions(8, [0], {8}), set())
        self.assertEqual(required_positions(8, [0, 1], {4}), set())
        self.assertEqual(required_positions(8, [0], {8, 9}), set())
        self.assertEqual(required_positions(8, [2], {4, 5}), {11})
        for cache in [{4}, {8}, {8, 9}, {4, 5}, {2, 8}]:
            self.verify([0, 2], {p: self.tree.node(p) for p in cache})

    def test_random_small_trees_and_independent_full_paths(self):
        rng = random.Random(7)
        for size in range(1, 34):
            tree = MerkleTree([rng.randbytes(rng.randrange(0, 40)) for _ in range(size)])
            self.assertEqual(tree.root, independent_root(tree.records))
            for i in range(size):
                digest, pos = hashlib.sha256(b'\x00' + tree.records[i]).digest(), tree.base + i
                while pos > 1:
                    sibling = tree.node(pos ^ 1)
                    digest = hashlib.sha256(b'\x01' + (sibling + digest if pos & 1 else digest + sibling)).digest()
                    pos //= 2
                self.assertEqual(digest, tree.root)
            for _ in range(20):
                targets = rng.sample(range(size), rng.randrange(size + 1))
                positions = rng.sample(range(2, 2 * tree.base), rng.randrange(2 * tree.base - 1))
                self.verify(targets, {p: tree.node(p) for p in positions}, tree)

    def test_all_four_leaf_cache_subsets(self):
        tree = MerkleTree([b'a', b'b', b'c', b'd'])
        for bits in range(64):
            cache = {p: tree.node(p) for p in range(2, 8) if bits & (1 << (p - 2))}
            for count in range(5):
                for targets in itertools.combinations(range(4), count):
                    self.verify(list(targets), cache, tree)

    def test_four_leaf_frontier_is_minimal_against_bruteforce(self):
        def closure(nodes):
            nodes = set(nodes)
            for parent in [3, 2, 1]:
                if 2 * parent in nodes and 2 * parent + 1 in nodes:
                    nodes.add(parent)
            return nodes

        for bits in range(64):
            cached = {p for p in range(2, 8) if bits & (1 << (p - 2))}
            trusted = closure(cached) | {1}
            for target_bits in range(16):
                targets = [i for i in range(4) if target_bits & (1 << i)]
                leaves = {4 + i for i in targets}
                required = required_positions(4, targets, cached)
                candidates = set(range(2, 8)) - cached - leaves
                for count in range(len(required)):
                    for proof in itertools.combinations(candidates, count):
                        available = closure(cached | leaves | set(proof))
                        valid = True
                        for leaf in leaves:
                            pos = leaf
                            while pos not in trusted:
                                if pos ^ 1 not in available:
                                    valid = False
                                    break
                                pos //= 2
                        self.assertFalse(valid, (cached, targets, required, proof))

    def test_tamper_wrong_root_version_and_cached_leaf(self):
        payload, _ = self.verify([0])
        for offset in [12, 60, len(payload) - 1]:
            corrupted = bytearray(payload)
            corrupted[offset] ^= 1
            with self.assertRaises(ValueError):
                verify_response(bytes(corrupted), 8, self.tree.root, 0, [0], {})
        for root, version in [(bytes(32), 0), (self.tree.root, 1)]:
            with self.assertRaises(ValueError):
                verify_response(payload, 8, root, version, [0], {})
        payload = make_response(self.tree, [0], {8: self.tree.node(8)})
        altered = bytearray(payload)
        altered[-1] ^= 1
        with self.assertRaises(ValueError):
            verify_response(bytes(altered), 8, self.tree.root, 0, [0], {8: self.tree.node(8)})
        payload = make_response(self.tree, [0], {4: self.tree.node(4)})
        altered = bytearray(payload)
        altered[-1] ^= 1
        with self.assertRaises(ValueError):
            verify_response(bytes(altered), 8, self.tree.root, 0, [0], {4: self.tree.node(4)})

    def test_strict_wire_parsing(self):
        payload, _ = self.verify([0, 2])
        for length in range(len(payload)):
            with self.assertRaises(ValueError):
                verify_response(payload[:length], 8, self.tree.root, 0, [0, 2], {})
        for bad in [payload + b'x', b'NOPE' + payload[4:]]:
            with self.assertRaises(ValueError):
                verify_response(bad, 8, self.tree.root, 0, [0, 2], {})
        with self.assertRaises(ValueError):
            verify_response(payload, 8, self.tree.root, 0, [2, 0], {})
        # Drop a complete proof entry and adjust its count, preserving valid framing.
        altered = bytearray(payload[:-36])
        struct.pack_into('>I', altered, 48, len(decode_response(payload)[3]) - 1)
        with self.assertRaises(ValueError):
            verify_response(bytes(altered), 8, self.tree.root, 0, [0, 2], {})
        # Add an unsolicited root hash with otherwise valid framing.
        altered = bytearray(payload + struct.pack('>I', 1) + self.tree.root)
        struct.pack_into('>I', altered, 48, len(decode_response(payload)[3]) + 1)
        with self.assertRaises(ValueError):
            verify_response(bytes(altered), 8, self.tree.root, 0, [0, 2], {})

    def test_padding_and_updates(self):
        tree = MerkleTree([b'a', b'b', b'c'])
        self.assertEqual(tree.base, 4)
        self.assertEqual(tree.node(7), hashlib.sha256(b'\x02').digest())
        self.verify([2], tree=tree)
        with self.assertRaises(ValueError):
            make_response(tree, [3], {})
        old = make_response(tree, [0], {})
        self.assertEqual(tree.update({0: b'changed', 2: b'other'}), {1, 2, 3, 4, 6})
        self.assertEqual(tree.version, 1)
        self.assertEqual(tree.root, independent_root(tree.records))
        self.assertEqual(tree.update({0: b'changed'}), set())
        self.assertEqual(tree.version, 1)
        self.verify([0, 2], tree=tree)
        with self.assertRaises(ValueError):
            verify_response(old, tree.base, tree.root, tree.version, [0], {})
        root = tree.root
        with self.assertRaises(ValueError):
            tree.update({0: b'valid', 3: b'invalid'})
        self.assertEqual(tree.root, root)
        single = MerkleTree([b'a'])
        self.verify([0], tree=single)
        self.assertEqual(single.update({0: b'b'}), {1})
        self.verify([0], tree=single)

    def test_inputs_and_full_cache(self):
        for base in [0, 3, -2, True]:
            with self.assertRaises(ValueError):
                required_positions(base, [], set())
        for targets, cache in [([0, 0], set()), ([8], set()), ([-1], set()), ([], {1}), ([], {16})]:
            with self.assertRaises(ValueError):
                required_positions(8, targets, cache)
        self.assertEqual(set(full_cache(self.tree)), set(range(8, 16)))
        self.assertEqual(set(full_cache(self.tree, 'tree')), set(range(2, 16)))
        self.verify([0, 7], full_cache(self.tree))
        self.assertEqual(full_cache(MerkleTree([b'a'])), {})
        with self.assertRaises(ValueError):
            MerkleTree([])

    def test_certified_cache_direct_hits_never_scan_residents(self):
        class NoScanCache(AuthenticatedCache):
            def __iter__(self):
                raise AssertionError('resident scan')

            def values(self):
                raise AssertionError('resident value scan')

            def items(self):
                raise AssertionError('resident item scan')

        entries = full_cache(self.tree)
        cache = NoScanCache(8, self.tree.root, 0, entries)
        self.assertEqual(cache.backing_dict_bytes, sys.getsizeof(dict(entries)))
        entries[8] = bytes(32)
        payload = make_response(self.tree, [0, 7], cache)
        self.assertEqual(decode_response(payload)[3], {})
        available = verify_response(payload, 8, self.tree.root, 0, [0, 7], cache)
        self.assertEqual(available[1], self.tree.root)
        self.assertEqual(available[8], self.tree.node(8))
        self.assertEqual(available[15], self.tree.node(15))
        with self.assertRaises(TypeError):
            cache._entries[8] = bytes(32)
        bad = bytearray(payload)
        bad[-1] ^= 1
        with self.assertRaises(ValueError):
            verify_response(bytes(bad), 8, self.tree.root, 0, [0, 7], cache)
        # A shape-valid cache from another context cannot authorize this response.
        for base, root, version in [(4, self.tree.root, 0), (8, bytes(32), 0), (8, self.tree.root, 1)]:
            stale = AuthenticatedCache(base, root, version, {})
            with self.assertRaises(ValueError):
                verify_response(payload, 8, self.tree.root, 0, [0, 7], stale)
            with self.assertRaises(ValueError):
                make_response(self.tree, [0, 7], stale)
        for malformed in [{1: bytes(32)}, {16: bytes(32)}, {8: b'short'}]:
            with self.assertRaises(ValueError):
                AuthenticatedCache(8, self.tree.root, 0, malformed)
            with self.assertRaises(ValueError):
                verify_response(payload, 8, self.tree.root, 0, [0, 7], malformed)
        self.verify([0, 2], AuthenticatedCache(8, self.tree.root, 0, {4: self.tree.node(4)}))

    def test_verified_cache_advance_is_local_and_atomic(self):
        class NoScanCache(AuthenticatedCache):
            def __iter__(self):
                raise AssertionError('resident scan during delta update')

        oldroot = self.tree.root
        oldpayload = make_response(self.tree, [0, 7], {})
        cache = NoScanCache(8, oldroot, 0, full_cache(self.tree))
        backing = cache._storage
        backing_bytes = cache.backing_dict_bytes
        old_entries = dict(backing)
        changed = self.tree.update({0: b'updated', 7: b'last'})
        delta = {pos: self.tree.node(pos) for pos in changed}
        invalid = [({8: self.tree.node(8), 16: bytes(32)}, self.tree.root, 1),
                   ({8: b'bad'}, self.tree.root, 1),
                   ({1: bytes(32)}, self.tree.root, 1),
                   (delta, b'bad', 1), (delta, self.tree.root, 0)]
        for nodes, root, version in invalid:
            with self.assertRaises(ValueError):
                cache.advance_verified(nodes, root, version)
            self.assertEqual(cache.root, oldroot)
            self.assertEqual(cache.version, 0)
            self.assertEqual(dict(backing), old_entries)
        self.assertEqual(cache.advance_verified(delta, self.tree.root, 1), 2)
        self.assertIs(cache._storage, backing)
        self.assertEqual(cache.backing_dict_bytes, backing_bytes)
        self.assertEqual(set(backing), set(old_entries))
        for pos in backing:
            self.assertEqual(cache[pos], self.tree.node(pos))
        with self.assertRaises(ValueError):
            verify_response(oldpayload, 8, oldroot, 0, [0, 7], cache)
        payload = make_response(self.tree, [0, 7], cache)
        available = verify_response(payload, 8, self.tree.root, 1, [0, 7], cache)
        self.assertEqual(available[8], self.tree.node(8))
        self.assertEqual(available[15], self.tree.node(15))

    def test_loader(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'data.csv'
            path.write_text('b,a\n001,"é, x"\n002, a \n', encoding='utf-8')
            records = load_records(path)
            self.assertEqual(json.loads(records[0]), {'a': 'é, x', 'b': '001'})
            self.assertEqual(json.loads(records[1])['a'], ' a ')
            for contents in ['a,a\nx,y\n', 'a,b\nx\n', 'a\nx,y\n', 'a\nx\nx\n', 'a\n']:
                path.write_text(contents)
                with self.assertRaises(ValueError):
                    load_records(path)


if __name__ == '__main__':
    unittest.main()
