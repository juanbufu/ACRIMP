import unittest
from unittest.mock import patch

from screening.binding_workloads import rival, policies
from screening.daily_binding import replay, auth


class MirrorTest(unittest.TestCase):
    def setUp(self):
        self.keys = [b'\x12' + i.to_bytes(19,'big') for i in range(1,12)]
        self.mapping = {k:i+1 for i,k in enumerate(self.keys[:10])}
        self.state = auth.State(self.mapping)
        self.client = policies.make_client('points',policies.NEVER)
        self.memo = replay.NodeMemo(True)
        self.i = 0

    def query(self,keys,impl=rival.execute_mirror):
        self.i += 1
        r = replay.Row(self.i,0,0,'','lookup',tuple(keys),(),tuple(self.mapping.get(k,0) for k in keys))
        return impl(r,self.client,self.memo,self.state,{})

    def test_stale_keys_and_absence(self):
        a,b,c = self.keys[0],self.keys[1],self.keys[-1]
        self.query([a,c])
        self.assertEqual(self.query([a,b,c])['reused_keys'],2)
        self.state.update([(a,92),(c,31)])
        self.mapping.update({a:92,c:31})
        self.assertEqual(self.query([a,b,c])['reused_keys'],0)
        self.assertEqual(self.client.cell(a)[2],92)

    def test_malicious_omission(self):
        a,b = self.keys[:2]
        self.query([a])
        with patch.object(rival.Mirror,'has',return_value=True):
            with self.assertRaises(ValueError):
                self.query([a,b])
        self.assertIsNone(self.client.cell(b))

    def test_collisions_follow_same_online_eviction(self):
        keys = [b'\x12'+i.to_bytes(17,'big')+b'\x00\x01' for i in range(8)]
        self.query(keys)
        self.assertEqual(self.query(keys)['reused_keys'],4)

    def test_compact_address_reference_after_key_changes(self):
        a,b=self.keys[:2]
        cold=self.query([a,b],rival.execute_ref)
        self.state.update([(a,84)])
        self.mapping[a]=84
        warm=self.query([b,a],rival.execute_ref)
        self.assertLess(warm['request_B'],cold['request_B'])
        self.assertEqual(warm['reused_keys'],0)
        self.assertEqual(self.client.cell(a)[2],84)

    def test_invalid_address_reference(self):
        with self.assertRaises(ValueError):
            rival.decode_refs(replay.Reader(b'\x01\xff\xff'),1,rival.Mirror())
        with self.assertRaises(ValueError):
            rival.decode_refs(replay.Reader(b'\x80'),1,rival.Mirror())

    def test_compression_is_bounded_and_round_trips(self):
        cold=self.query(self.keys,rival.execute_deflate)
        warm=self.query(self.keys,rival.execute_deflate)
        self.assertLess(warm['request_B'],cold['request_B'])
        self.assertLessEqual(warm['peak_cache_B'],replay.LIMIT)
        self.assertEqual(warm['reused_keys'],len(self.keys))
