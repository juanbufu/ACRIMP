import hashlib
import json
import struct
from pathlib import Path
import tempfile
import unittest

from acrimp.core import AuthenticatedCache, MerkleTree, full_cache, load_records
from acrimp.runner import (METHODS, Loopback, increase_reward, run_benchmark,
                               validate_full, verify_update)


def independent_root(records):
    leaves = [hashlib.sha256(b'\x00' + record).digest() for record in records]
    base = 1 << (len(leaves) - 1).bit_length()
    leaves += [hashlib.sha256(b'\x02').digest()] * (base - len(leaves))
    while len(leaves) > 1:
        leaves = [hashlib.sha256(b'\x01' + leaves[i] + leaves[i + 1]).digest()
                  for i in range(0, len(leaves), 2)]
    return leaves[0].hex()


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'fixture.csv'
        self.data.write_text('address,hopUserTokens,totalTokens\na,1,10\nb,2,20\nc,3,30\nd,4,40\ne,5,50\n')
        self.trace = {'name': 'fixture', 'seed': 7, 'batches': [[0], [1, 3], [0, 2], [4], [0, 4]],
                      'updates': {'2': [0, 4]}}

    def test_all_methods_authenticate_updates_and_account_transport(self):
        records = load_records(self.data)
        for index in (0, 4):
            records[index] = increase_reward(records[index])
        root = independent_root(records)
        for method in METHODS:
            with self.subTest(method=method):
                result = run_benchmark(self.data, self.trace, method, 3, plan_every=1)
                self.assertEqual(result['final_root'], root)
                self.assertEqual(result['final_version'], 1)
                self.assertEqual(len(result['update_logs']), 1)
                for row in result['batch_logs']:
                    self.assertEqual(row['wire_bytes'], row['request_wire_bytes'] + row['response_wire_bytes'])
                    self.assertGreater(row['verification_decode_ns'], 0)
                    if not method.startswith('full_') and method != 'working_set':
                        self.assertLessEqual(row['cache_entries'], 3)
                if method.startswith('full_'):
                    self.assertGreater(result['initialization']['wire_bytes'], 0)
                    self.assertTrue(all(row['proof_hashes'] == 0 for row in result['batch_logs']))
                self.assertGreater(result['totals']['wire_bytes'], 0)

    def test_compression_and_full_initialization_tamper(self):
        tree = MerkleTree(load_records(self.data))
        for compression in ('none', 'gzip'):
            channel = Loopback(tree, compression)
            try:
                payload, info = channel.exchange({'operation': 'init', 'kind': 'tree'})
                self.assertEqual(validate_full(payload, tree.base, tree.root, 0, 'tree'), full_cache(tree, 'tree'))
                corrupted = payload[:-1] + bytes([payload[-1] ^ 1])
                with self.assertRaises(ValueError):
                    validate_full(corrupted, tree.base, tree.root, 0, 'tree')
                self.assertGreater(info['wire_bytes'], 0)
            finally:
                channel.close()

    def test_full_initialization_sends_only_real_leaves_and_checks_header(self):
        tree = MerkleTree(load_records(self.data))
        channel = Loopback(tree, 'none')
        try:
            tree_payload, _ = channel.exchange({'operation': 'init', 'kind': 'tree'})
            leaf_payload, _ = channel.exchange({'operation': 'init', 'kind': 'leaves'})
            self.assertEqual(tree_payload, leaf_payload)
            self.assertEqual(len(tree_payload), 52 + 32 * len(tree.records))
            for kind in ('tree', 'leaves'):
                self.assertEqual(validate_full(tree_payload, tree.base, tree.root, 0, kind,
                                               record_count=len(tree.records)), full_cache(tree, kind))
            malformed = [tree_payload[:-1], tree_payload + b'x']
            for offset in (0, 12, len(tree_payload) - 1):
                changed = bytearray(tree_payload)
                changed[offset] ^= 1
                malformed.append(bytes(changed))
            for offset, value in ((44, 4), (48, 4), (48, 0)):
                changed = bytearray(tree_payload)
                struct.pack_into('>I', changed, offset, value)
                malformed.append(bytes(changed))
            for payload in malformed:
                with self.assertRaises(ValueError):
                    validate_full(payload, tree.base, tree.root, 0, 'tree', record_count=len(tree.records))
        finally:
            channel.close()

    def test_canopy_complete_prefix_initialization(self):
        tree = MerkleTree(load_records(self.data))
        channel = Loopback(tree, 'none')
        try:
            payload, _ = channel.exchange({'operation': 'init', 'kind': 'canopy', 'capacity': 6})
            nodes = validate_full(payload, tree.base, tree.root, 0, 'canopy')
            self.assertEqual(set(nodes), set(range(2, 8)))
            corrupted = payload[:-1] + bytes([payload[-1] ^ 1])
            with self.assertRaises(ValueError):
                validate_full(corrupted, tree.base, tree.root, 0, 'canopy')
        finally:
            channel.close()

    def test_update_tamper_rejected(self):
        tree = MerkleTree(load_records(self.data))
        root = tree.root
        channel = Loopback(tree, 'none')
        try:
            payload, _ = channel.exchange({'operation': 'update', 'targets': [0, 4]})
            corrupted = payload[:-1] + bytes([payload[-1] ^ 1])
            with self.assertRaises((ValueError, json.JSONDecodeError)):
                verify_update(corrupted, tree.base, root, 0, [0, 4], {}, tree.root, tree.version)
            result = verify_update(payload, tree.base, root, 0, [0, 4], {}, tree.root, tree.version)
            self.assertEqual(result[0], tree.root)
            with self.assertRaises(ValueError):
                verify_update(payload, tree.base, root, 0, [0, 4], {}, bytes(32), tree.version)
        finally:
            channel.close()

    def test_full_tree_update_does_not_scan_residents(self):
        class NoScanCache(AuthenticatedCache):
            def __iter__(self):
                raise AssertionError('update scanned the full resident cache')

        tree = MerkleTree(load_records(self.data))
        old_root = tree.root
        cache = NoScanCache(tree.base, old_root, 0, full_cache(tree, 'tree'))
        channel = Loopback(tree, 'none')
        try:
            channel.exchange({'operation': 'init', 'kind': 'tree'})
            payload, _ = channel.exchange({'operation': 'update', 'targets': [0], 'full': True})
            root, version, refreshed, writes = verify_update(
                payload, tree.base, old_root, 0, [0], cache, tree.root, tree.version, full=True)
            self.assertIs(refreshed, cache)
            self.assertEqual(root, tree.root)
            self.assertEqual(version, 1)
            self.assertGreater(writes, 0)
        finally:
            channel.close()

    def test_bad_trace_and_configuration(self):
        for trace in ({'batches': [[0]], 'input_sha256': 'wrong'}, {'batches': [[0]], 'record_count': 99}, {'batches': [[5]]}, {'batches': [[0, 0]]}, {'batches': [[0]], 'updates': {'2': [0]}}):
            with self.assertRaises(ValueError):
                run_benchmark(self.data, trace)
        with self.assertRaises(ValueError):
            run_benchmark(self.data, self.trace, plan_every=0)


if __name__ == '__main__':
    unittest.main()
