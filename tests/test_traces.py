import unittest
from acrimp.traces import generate
class TraceTests(unittest.TestCase):
 def test_determinism_bounds(self):
  for name in ('uniform','bundles','drift','updates'):
   t=generate(150,name,17,32,8)
   self.assertEqual(t,generate(150,name,17,32,8))
   for b in t['batches']:
    self.assertEqual(len(b),8);self.assertEqual(len(set(b)),8)
    self.assertTrue(all(0<=i<150 for i in b))
   self.assertEqual(bool(t['updates']),name=='updates')
if __name__=='__main__':unittest.main()
