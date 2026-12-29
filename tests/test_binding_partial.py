import unittest
from unittest.mock import patch

from screening.binding_workloads import partial, policies
from screening.daily_binding import auth, replay


class PartialWitnessTest(unittest.TestCase):
    def setUp(self):
        self.keys = [b'\x11' + i.to_bytes(19, 'big') for i in range(1, 12)]
        self.mapping = {k:i+1 for i,k in enumerate(self.keys)}
        self.state = auth.State(self.mapping)
        self.session = policies.make_client('points', 65535), replay.NodeMemo(True)
        self.version = 0

    def query(self, keys):
        self.version += 1
        row = replay.Row(self.version, 0, 0, '', 'lookup', tuple(keys), (),
                         tuple(self.mapping.get(k, 0) for k in keys))
        return partial.execute_partial(row, *self.session, self.state, {})

    def test_mask_validation(self):
        a,b,c = self.keys[:3]
        root = b'r'*32
        hint = partial.make_offer([a,b,c], {a:(root,), b:(root,), c:None})
        self.assertEqual(partial.partition([a,b,c], hint), ([a,b],[c]))
        for mask in (b'', b'\x07', b'\x83', b'\x02', b'\x03\x00'):
            with self.assertRaises(ValueError):
                partial.partition([a,b,c],root+mask)

    def test_success_and_stale_fallback(self):
        a,b,c,d = self.keys[:4]
        self.query([a,b])
        self.assertEqual(self.query([a,b,c])['reused_keys'], 2)
        self.state.update([(a, 77)])
        self.mapping[a] = 77
        result = self.query([a,b,d])
        self.assertEqual(result['root_mismatches'], 1)
        self.assertEqual(result.get('reused_keys',0), 0)
        self.assertEqual(self.session[0].cell(a)[2], 77)

    def test_omitted_witness_under_stale_root(self):
        a,b,d = self.keys[0],self.keys[4],self.keys[9]
        self.query([a,b])
        self.state.update([(a, 77)])
        self.mapping[a] = 77
        real = self.state.point_proof
        with patch.object(self.state,'point_proof',side_effect=lambda s,keys:real(s,[d])):
            with self.assertRaises(ValueError):
                self.query([a,b,d])
