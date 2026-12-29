import unittest
from screening.adaptive_repair import AdaptivePolicy, run_case

class AdaptiveRepairTests(unittest.TestCase):
    def setUp(self):
        self.records=[('record %04d '%i).encode()*20 for i in range(256)]
        self.corrupt=list(self.records)
        self.corrupt[17]=b'X'+self.corrupt[17][1:]
        self.corrupt[113]=b'X'+self.corrupt[113][1:]

    def test_actual_recovery_and_clean(self):
        for rtt in (0,1,10,1000):
            r=run_case(self.records,self.corrupt,'raw',rtt_ms=rtt)
            self.assertEqual(r['recovered_changed_records'],2)
            self.assertGreaterEqual(r['rounds'],2)
        clean=run_case(self.records,self.records,'raw')
        self.assertEqual(clean['rounds'],1)
        self.assertEqual(clean['policy_ms'],0)
        self.assertEqual(clean['decision_log'],[])

    def test_policy_has_only_observed_inputs(self):
        a=AdaptivePolicy(self.corrupt,'raw',1,1000000,.001)
        b=AdaptivePolicy(list(self.corrupt),'raw',1,1000000,.001)
        self.assertEqual(a.decide(1,256),b.decide(1,256))
        self.assertNotIn('server',a.__dict__)
        self.assertNotIn('clean',a.__dict__)
        self.assertNotIn('fault_positions',a.__dict__)

    def test_tampered_diagnosis_and_repair(self):
        with self.assertRaisesRegex(ValueError,'unauthenticated'):
            run_case(self.records,self.corrupt,'raw',rtt_ms=0,fault_in_diagnostics=True)
        with self.assertRaisesRegex(ValueError,'unauthenticated'):
            run_case(self.records,self.corrupt,'raw',rtt_ms=1000,fault_in_repair=True)

    def test_prior_and_network_validation(self):
        for kwargs in ({'rtt_ms':-1},{'bandwidth_bytes_s':0},{'prior_fault_rate':2}):
            with self.assertRaises(ValueError):AdaptivePolicy(self.corrupt,codec='raw',**kwargs)

if __name__=='__main__':unittest.main()
