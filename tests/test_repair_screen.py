import unittest
from screening.repair import run_case, verify_children, records_read, records_wire
from acrimp.core import MerkleTree

class RepairScreenTests(unittest.TestCase):
    def test_repair_and_clean(self):
        records=[('row-%03d'%i).encode() for i in range(64)]
        corrupt=list(records);corrupt[17]=b'bad-017';corrupt[18]=b'bad-018'
        for method in ('full','fixed:1','fixed:4','fixed:16','fixed:64','lazyfixed:4','lazyfixed:16','bisect:1','bisect:4','bisect:16','cost:0','cost:1024','jump4:4','jump16:4','jump64:16'):
            with self.subTest(method=method):
                result=run_case(records,corrupt,method)
                self.assertGreater(result['replaced_records'],0)
                self.assertEqual(run_case(records,records,method)['replaced_records'],0)

    def test_tampered_children_fail(self):
        records=[b'normal record'*20 for _ in range(64)]
        corrupt=list(records);corrupt[0]=b'changed record'*20
        with self.assertRaisesRegex(ValueError,'unauthenticated children'):
            run_case(records,corrupt,'bisect:1',fault_in_diagnostics=True)

    def test_binding_and_record_parser(self):
        tree=MerkleTree([b'a',b'b'])
        verify_children(tree.root,tree.node(2),tree.node(3))
        with self.assertRaises(ValueError): verify_children(tree.root,tree.node(3),tree.node(2))
        self.assertEqual(records_read(records_wire([b'a',b'b'])),[b'a',b'b'])
        for bad in (b'',records_wire([b'a'])+b'X',records_wire([b'a'])[:-1]):
            with self.assertRaises(ValueError): records_read(bad)

if __name__=='__main__':unittest.main()
