"""Independent accounting checks, not another implementation of selection."""
import tempfile, unittest
from pathlib import Path
from acrimp.runner import run_benchmark

class AccountingTests(unittest.TestCase):
 def test_working_set_is_causal_and_can_hit_without_preload(self):
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp)/'data.csv'
   data.write_text('address,hopUserTokens,totalTokens\na,1,1\nb,2,2\nc,3,3\nd,4,4\n')
   trace={'name':'repeat','batches':[[0],[0],[0]],'updates':{}}
   r=run_benchmark(data,trace,'working_set',0)
   self.assertEqual(r['initialization']['wire_bytes'],0)
   self.assertGreater(r['batch_logs'][0]['proof_hashes'],0)
   self.assertEqual([x['proof_hashes'] for x in r['batch_logs'][1:]],[0,0])
   self.assertGreater(r['batch_logs'][0]['admitted'],0)
   self.assertTrue(r['full_baseline_unconstrained'])
   self.assertEqual(r['totals']['wire_bytes'],sum(x['request_wire_bytes']+x['response_wire_bytes'] for x in r['batch_logs']))
   # Expensive planner must not run after the known terminal query.
   g=run_benchmark(data,trace,'joint',2,plan_every=1)
   self.assertEqual(g['batch_logs'][-1]['planning_ns'],0)
 def test_identical_trace_deterministic_wire_and_roots(self):
  with tempfile.TemporaryDirectory() as tmp:
   data=Path(tmp)/'data.csv'
   data.write_text('address,hopUserTokens,totalTokens\na,1,1\nb,2,2\nc,3,3\nd,4,4\n')
   trace={'name':'repeat','batches':[[0,1],[1,2],[0,3],[1,3]],'updates':{'2':[0]}}
   a=run_benchmark(data,trace,'joint',2,plan_every=1)
   b=run_benchmark(data,trace,'joint',2,plan_every=1)
   self.assertEqual(a['final_root'],b['final_root'])
   self.assertEqual(a['totals']['wire_bytes'],b['totals']['wire_bytes'])
   self.assertEqual([x['proof_hashes'] for x in a['batch_logs']],[x['proof_hashes'] for x in b['batch_logs']])

if __name__=='__main__':unittest.main()
