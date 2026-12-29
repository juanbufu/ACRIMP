import unittest
from screening.eager_adaptive_repair import run_case,choose_actions
from screening.repair import run_case as fixed

class EagerAdaptiveRepairTests(unittest.TestCase):
    def setUp(self):
        self.records=[('record %04d '%i).encode()*20 for i in range(256)]
        self.corrupt=list(self.records)
        for i in (17,113):self.corrupt[i]=b'X'+self.corrupt[i][1:]

    def test_high_rtt_matches_fixed_wire(self):
        a=run_case(self.records,self.corrupt,64,'raw',rtt_ms=1000)
        b=fixed(self.records,self.corrupt,'fixed:64','raw')
        self.assertEqual(a['total_bytes'],b['total_bytes'])
        self.assertEqual(a['rounds'],b['rounds'])
        self.assertEqual(a['recovered_changed_records'],2)
        self.assertEqual(a['diagnosed_nodes'],0)

    def test_clean_no_planning(self):
        r=run_case(self.records,self.records,16,'raw')
        self.assertEqual(r['rounds'],1);self.assertEqual(r['policy_ms'],0)

    def test_bad_authentication_rejected(self):
        for kwargs in ({'fault_in_cut':True},{'fault_in_diagnostics':True,'rtt_ms':0},
                       {'fault_in_repair':True,'rtt_ms':1000}):
            with self.assertRaisesRegex(ValueError,'unauthenticated'):
                run_case(self.records,self.corrupt,64,'raw',**kwargs)

    def test_finer_repair_and_prior_independence(self):
        a=run_case(self.records,self.corrupt,64,'raw',rtt_ms=0,prior_fault_rate=0)
        b=run_case(self.records,self.corrupt,64,'raw',rtt_ms=0,prior_fault_rate=1)
        self.assertGreater(a['diagnosed_nodes'],0)
        self.assertEqual(a['recovered_changed_records'],2)
        self.assertEqual(a['total_bytes'],b['total_bytes'])
        self.assertEqual(a['decision_log'],b['decision_log'])

    def test_invalid_size(self):
        with self.assertRaises(ValueError):run_case(self.records,self.corrupt,3)

if __name__=='__main__':unittest.main()
