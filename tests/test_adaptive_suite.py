import unittest
from screening.adaptive_suite import corrupt, latency, pick_fixed, METHODS


class AdaptiveSuiteTests(unittest.TestCase):
    def test_same_faults_and_no_length_leak(self):
        data=[f'payload {i:05d}'.encode() for i in range(4096)]
        for mode in ['clean','sparse1','sparse8','burst8','rate001','dense25']:
            damaged,count=corrupt(data,mode,43)
            self.assertEqual(damaged,corrupt(data,mode,43)[0])
            self.assertEqual(count,sum(a!=b for a,b in zip(data,damaged)))
            self.assertTrue(all(len(a)==len(b) for a,b in zip(data,damaged)))
        self.assertNotEqual(corrupt(data,'sparse8',43)[0],corrupt(data,'sparse8',71)[0])

    def test_latency_units_and_train_selection(self):
        self.assertAlmostEqual(latency({'cpu_ms':2,'total_bytes':125000,'rounds':3},125000,10),1032)
        train=[{'method':m,'cpu_ms':10,'total_bytes':1000+i*100,'rounds':3} for i,m in enumerate(METHODS)]
        winner,_=pick_fixed(train,('test',125000,10))
        self.assertEqual(winner,'full')
