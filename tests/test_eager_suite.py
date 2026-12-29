import unittest
from screening.eager_suite import damage, tuned, BASELINES, INITIAL_WIDTHS


class EagerSuiteTests(unittest.TestCase):
    def test_burst_is_exactly_contiguous_and_same_length(self):
        rows=[f'row-{i:05d}'.encode() for i in range(4096)]
        changed,count=damage(rows,'burst256',97)
        indices=[i for i,(a,b) in enumerate(zip(rows,changed)) if a!=b]
        self.assertEqual(count,256)
        self.assertEqual(indices,list(range(indices[0],indices[0]+256)))
        self.assertEqual(list(map(len,rows)),list(map(len,changed)))
        self.assertEqual(changed,damage(rows,'burst256',97)[0])

    def test_tuning_uses_declared_network_and_train_scores(self):
        data=[{'policy':m,'cpu_ms':1,'total_bytes':100+i,'rounds':2} for i,m in enumerate(BASELINES)]
        for w in INITIAL_WIDTHS:
            data.append({'policy':'eager','network':'test','initial_width':w,'cpu_ms':1,'total_bytes':w,'rounds':2})
            data.append({'policy':'eager','network':'other','initial_width':w,'cpu_ms':10000,'total_bytes':0,'rounds':10})
        result=tuned(data,('test',1000,10))
        self.assertEqual(result['baseline'],'full')
        self.assertEqual(result['initial_width'],16)
        self.assertEqual(len(result['family_winners']),4)
