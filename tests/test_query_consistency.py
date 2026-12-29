import unittest
from queryscreen.consistency import build_manifest, verify, readiness, digest

class ConsistencyTests(unittest.TestCase):
    def setUp(self):
        self.request = dict(chain_id=1, block_upper=100, list_version='v2', predicate_digest=digest({'to':'list'}))
        self.rows = [{'id':1,'value':'100'},{'id':2,'value':'200'}]
        self.deps = {'events:0':'e2','list':'v2'}
        self.manifest = build_manifest(self.request, self.deps, self.rows)
    def test_exact_and_empty(self):
        self.assertTrue(verify(self.request,self.manifest,self.deps,self.rows))
        empty=build_manifest(self.request,self.deps,[])
        self.assertTrue(verify(self.request,empty,self.deps,[]))
        self.assertFalse(verify(self.request,self.manifest,self.deps,[]))
    def test_omit_change_and_duplicate(self):
        self.assertFalse(verify(self.request,self.manifest,self.deps,self.rows[:1]))
        self.assertFalse(verify(self.request,self.manifest,self.deps,self.rows+[self.rows[0]]))
        self.assertFalse(verify(self.request,self.manifest,self.deps,[{'id':1,'value':'101'},self.rows[1]]))
    def test_wrong_context_and_stale_dependency(self):
        for key,value in [('chain_id',2),('block_upper',99),('list_version','v1'),('predicate_digest','x')]:
            wrong=dict(self.request,**{key:value})
            self.assertFalse(verify(wrong,self.manifest,self.deps,self.rows))
        self.assertFalse(verify(self.request,self.manifest,dict(self.deps,list='v1'),self.rows))
    def test_irrelevant_delay_and_shared_required_dependency(self):
        times={'events:0':20,'list':30,'events:1':90}
        self.assertEqual(readiness('global_barrier',self.deps,times),90)
        self.assertEqual(readiness('exact_query_vector',self.deps,times),30)
        self.assertEqual(readiness('query_manifest',self.deps,times),30)
        times['events:0']=100
        self.assertEqual(readiness('query_manifest',self.deps,times),100)

class BucketTests(unittest.TestCase):
    def test_authenticated_complete_bucket_without_result_commitment(self):
        from queryscreen.consistency import encoded, verify_bucket_join
        from acrimp.core import MerkleTree, make_response
        directory=['a','b']
        row={'chain_id':1,'to':'a','block_number':1,'transaction_hash':'tx','log_index':2}
        events=MerkleTree([encoded({'address':'a','events':[row]}),encoded({'address':'b','events':[]})])
        names=MerkleTree([encoded(directory)])
        trusted=dict(chain_id=1,block_upper=1,list_version='v1',directory_digest=digest(directory),
                     event_root=events.root.hex(),event_base=events.base,list_root=names.root.hex(),list_base=names.base)
        req=dict(chain_id=1,block_upper=1,list_version='v1',addresses=directory)
        lp=make_response(names,[0],{}); ep=make_response(events,[0,1],{})
        self.assertEqual(verify_bucket_join(req,trusted,directory,lp,ep),[row])
        with self.assertRaises(ValueError):verify_bucket_join(req,trusted,directory,lp,make_response(events,[0],{}))
        with self.assertRaises(ValueError):verify_bucket_join(req,trusted,['a'],lp,ep)
