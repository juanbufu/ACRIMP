import itertools
import unittest

from queryscreen.mixed_usdc import Client, METHODS, Snapshot, delta, patch, run_one
from queryscreen.mixed_usdc_oracle import optimum


def key(i):
    return i.to_bytes(20, 'big')


class MixedMembershipTest(unittest.TestCase):
    def setUp(self):
        archive = {}
        self.old = Snapshot((key(1), key(3), key(4)), archive)
        self.new = Snapshot((key(2), key(3), key(5)), archive)

    def test_verified_positives_negatives_and_replacements(self):
        for method in METHODS:
            client = Client()
            for s in (self.old, self.new, self.old):
                addresses = (key(0), key(2), key(3), key(6))
                _, _, matches, _ = run_one(s, addresses, bytes(32), client, method)
                self.assertEqual(matches, set(addresses).intersection(s.keys))
        # Prefix directories preserve multiplicity when two members have the same prefix.
        old, new = (b'ab', b'ab', b'cd'), (b'ab', b'zz')
        self.assertEqual(patch(old, delta(old, new, 2), 2), new)

    def test_reject_substituted_complete_directory(self):
        self.old.dirs['exact'] = self.new.dirs['exact']
        with self.assertRaisesRegex(ValueError, 'commitment'):
            run_one(self.old, (key(2),), bytes(32), Client(), 'exact')

    def test_oracle_matches_explicit_sequences(self):
        trace = [({'hash':'0x'+'00'*32}, s, (key(q),)) for s,q in
                 ((self.old,1),(self.new,2),(self.new,2),(self.old,4))]
        menu = ('boundary','p24','exact')
        def total(seq):
            client = Client()
            return sum(run_one(s, keys, bytes(32), client, method)[0]
                       for (_,s,keys), method in zip(trace,seq))
        self.assertEqual(optimum(trace,menu), min(map(total,itertools.product(menu,repeat=len(trace)))))
