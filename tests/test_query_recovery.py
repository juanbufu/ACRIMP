import unittest
import gzip
import json

from queryscreen.recovery import apply_response, coalesce, manifest, response
from queryscreen import recovery_auth as auth


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.old = {'a': {'value': 1}, 'b': {'value': 2}}
        self.new = {'b': {'value': 2}, 'c': {'value': 3}}
        self.anchor = manifest(2, 'predicate', self.new)

    def test_churn_cancels_for_immutable_events(self):
        logs = [({'c': {'value': 3}}, ['a']), ({'a': {'value': 1}}, ['c'])]
        adds, deletes = coalesce(logs)
        self.assertEqual(adds, {})
        self.assertEqual(deletes, [])

    def test_full_and_delta_equal_gold(self):
        for kind, payload in [('full', self.new), ('delta', ({'c': {'value': 3}}, ['a']))]:
            out = response(kind, payload, self.anchor)
            self.assertEqual(apply_response(self.old, out, self.anchor), self.new)

    def test_tamper_omission_and_wrong_version(self):
        for payload in [({'c': {'value': 9}}, ['a']), ({}, ['a']), ({'c': {'value': 3}}, [])]:
            with self.assertRaises(ValueError):
                apply_response(self.old, response('delta', payload, self.anchor), self.anchor)
        stale = dict(self.anchor, version=1)
        with self.assertRaises(ValueError):
            apply_response(self.old, response('full', self.new, stale), self.anchor)

    def test_empty_result(self):
        anchor = manifest(3, 'empty', {})
        self.assertEqual(apply_response(self.old, response('delta', ({}, ['a', 'b']), anchor), anchor), {})

    def test_authenticated_sequential_remove_then_readd(self):
        a, b = ('0x' + x * 40 for x in ['a', 'b'])
        buckets = {a: {'eventA': {'to': a}}, b: {'eventB': {'to': b}}}
        directory = {a: 0, b: 1}
        tree = auth.MerkleTree([auth.leaf(address, bucket) for address, bucket in buckets.items()])
        source = {'root': tree.root.hex(), 'base': tree.base, 'count': 2,
                  'directory_hash': auth.address_hash(directory)}
        lists = [{a, b}, {b}, {a, b}]
        logs = [auth.differences(lists[i], lists[i+1]) for i in range(2)]
        anchors = [{'version': i, 'source': auth.sha(auth.encode(source)),
                    'list_digest': auth.address_hash(roster)} for i, roster in enumerate(lists)]
        roster, cache, verified_directory = set(), {}, None
        for target, method in enumerate(['full_list_cached', 'rank', 'rank']):
            packet = auth.message(method, target-1, target, lists, logs, anchors,
                                  directory, buckets, tree, cold=target == 0)
            data = json.loads(gzip.decompress(auth.pack(packet)))
            roster, cache, verified_directory, result = auth.accept(
                data, anchors[target], source, target-1, roster, cache, verified_directory)
            self.assertEqual(result, {k:v for address in lists[target] for k,v in buckets[address].items()})
        self.assertEqual(set(packet['buckets']), {a})


if __name__ == '__main__':
    unittest.main()
