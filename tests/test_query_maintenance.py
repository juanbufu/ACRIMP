import hashlib
import unittest
from queryscreen.maintenance import METHODS,execute

class MaintenanceTests(unittest.TestCase):
    def test_same_batch_changes_and_empty(self):
        events=[(a,hashlib.sha256(str(i).encode()).digest()) for i,a in enumerate(['a','b','a','c','b','d'])]
        versions=[[{'a'},{'missing'}],[{'b','c'},{'a'}],[set(),{'a','d'}]]
        # Also independently scan all records for every epoch of this fixture.
        expected=[]
        for e,lists in enumerate(versions):
            end=len(events)*(e+1)//len(versions)
            expected.append(sum(len({i for i,(a,_) in enumerate(events[:end]) if a in q}) for q in lists))
        for method in METHODS:
            _,rows=execute(events,versions,method)
            self.assertEqual([r['result_events'] for r in rows],expected)
    def test_add_delete_restore_and_duplicate_records(self):
        events=[('a',bytes([i])*32) for i in range(4)]
        versions=[[{'a'}],[set()],[{'a'}],[{'a'}]]
        for method in METHODS:
            _,rows=execute(events,versions,method)
            self.assertEqual([r['result_events'] for r in rows],[1,0,3,4])

if __name__=='__main__':unittest.main()
