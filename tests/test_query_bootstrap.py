import gzip
import unittest
from acrimp.core import MerkleTree, make_response
from queryscreen.bootstrap import (accept, addr, boundary_ids, check_gaps, create_filter,
    encode, hash_bytes, leaf, packed_keys, response, split_wire, unpack_keys)

class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.keys=[bytes.fromhex(h) + bytes(17) for h in ['010201','010202','020400','050500']]
        self.roster=[self.keys[0],bytes.fromhex('010203')+bytes(17)]
        self.buckets={addr(k):{str(i):{'to':addr(k),'i':i}} for i,k in enumerate(self.keys)}
        self.tree=MerkleTree([leaf(addr(k),self.buckets[addr(k)]) for k in self.keys])
    def packet(self,width,ids=None):
        if width==-12:
            d=create_filter(self.keys);dp=gzip.compress(d);di=hash_bytes(d);ids=ids if ids is not None else boundary_ids(self.keys,self.roster)
        elif width:
            d=[k[:width] for k in self.keys];dp=packed_keys(d,width);di=hash_bytes(b''.join(d));ids=ids if ids is not None else [0,1]
        else:
            dp=b'';di=None;ids=ids if ids is not None else boundary_ids(self.keys,self.roster)
        ctx={'root':self.tree.root.hex(),'base':self.tree.base,'count':len(self.keys),'width':width,'dir_sha':di,'list_sha':hash_bytes(b''.join(self.roster))}
        fields=[encode(ctx),packed_keys(self.roster,20),dp,gzip.compress(make_response(self.tree,ids,{})),gzip.compress(encode({addr(self.keys[0]):self.buckets[addr(self.keys[0])]}))]
        return ctx,fields
    def test_collision_cannot_add_answer_and_all_collision_leaves_required(self):
        ctx,fields=self.packet(2)
        self.assertEqual(accept(response(fields),ctx),self.buckets[addr(self.keys[0])])
        ctx,bad=self.packet(2,[0]);self.assertRaises(ValueError,accept,response(bad),ctx)
    def test_absence_requires_adjacent_openings(self):
        ctx,fields=self.packet(0)
        self.assertEqual(accept(response(fields),ctx),self.buckets[addr(self.keys[0])])
        ctx,bad=self.packet(0,[0,2]);self.assertRaises(ValueError,accept,response(bad),ctx)
    def test_tampering(self):
        ctx,fields=self.packet(2)
        for offset,bad in [(0,encode(dict(ctx,root='0'*64))),(2,packed_keys([b'00']*4,2)),(4,gzip.compress(encode({})))]:
            changed=list(fields);changed[offset]=bad;self.assertRaises(ValueError,accept,response(changed),ctx)
    def test_bloom_positive_needs_exact_proof_and_bound_filter(self):
        ctx,fields=self.packet(-12)
        self.assertEqual(accept(response(fields),ctx),self.buckets[addr(self.keys[0])])
        bad=list(fields);bad[3]=gzip.compress(make_response(self.tree,[],{}));self.assertRaises(ValueError,accept,response(bad),ctx)
        bad=list(fields);bad[2]=gzip.compress(bytes(6));self.assertRaises(ValueError,accept,response(bad),ctx)
    def test_roundtrip_repeated_prefixes(self):
        a=[b'\x01\x02',b'\x01\x02',b'\x01\x05',b'\xff\xff']
        self.assertEqual(unpack_keys(packed_keys(a,2),2),a)
