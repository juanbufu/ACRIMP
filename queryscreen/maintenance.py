"""Small, standard-library screen of multi-query maintenance; not a chain proof system."""
from __future__ import annotations
import hashlib, struct, time
from collections import defaultdict

METHODS = ('full_indexed_requery', 'indexed_delta', 'shared_inverted_two_stage', 'joint_routing')

def digest(value):
    return hashlib.sha256(value).hexdigest()

def full_answers(index, lists):
    return [set().union(*(index.get(a,set()) for a in selected)) for selected in lists]

def commitment(ids, epoch, query_id, payload_hashes):
    h=hashlib.sha256(struct.pack('>II',epoch,query_id))
    for i in sorted(ids):
        h.update(struct.pack('>I',i)); h.update(payload_hashes[i])
    return h.digest()

def execute(events, query_versions, method, cuts=None):
    started=time.process_time_ns()
    index=defaultdict(set); subscribers=defaultdict(set)
    lists=[set() for _ in query_versions[0]]
    answers=[set() for _ in lists]
    epoch_rows=[]; auth_ms=0.; oracle_ms=0.; touched=0; route_probes=0
    initialization_ms=(time.process_time_ns()-started)/1e6
    hashes=[x[1] for x in events]
    cut=0; oracle_index=defaultdict(list)
    for epoch,new_lists in enumerate(query_versions):
        end=cuts[epoch] if cuts else len(events)*(epoch+1)//len(query_versions)
        start=time.process_time_ns()
        new_records=enumerate(events[cut:end],start=cut)
        added_buckets=defaultdict(set)
        for event_id,(address,_) in new_records: added_buckets[address].add(event_id)
        epoch_touch=0; epoch_probes=0
        removed=[old-new for old,new in zip(lists,new_lists)]
        added=[new-old for old,new in zip(lists,new_lists)]
        def change_lists():
            nonlocal epoch_touch,epoch_probes
            for q in range(len(lists)):
                for a in removed[q]:
                    values=index.get(a,set()); answers[q].difference_update(values)
                    epoch_touch+=len(values); epoch_probes+=1
                    if method.startswith('shared') or method=='joint_routing':
                        subscribers[a].discard(q)
                        if not subscribers[a]: del subscribers[a]
                for a in added[q]:
                    values=index.get(a,set()); answers[q].update(values)
                    epoch_touch+=len(values); epoch_probes+=1
                    if method.startswith('shared') or method=='joint_routing': subscribers[a].add(q)
        if method in ('joint_routing','indexed_delta'): change_lists()
        for a,values in added_buckets.items(): index[a].update(values)
        if method=='full_indexed_requery':
            answers=full_answers(index,new_lists)
            epoch_touch=sum(len(a) for a in answers);epoch_probes=sum(map(len,new_lists))
        elif method=='indexed_delta':
            for q,selected in enumerate(new_lists):
                # Shared event index and smaller-side intersection are available to this baseline.
                for a in selected & added_buckets.keys():
                    values=added_buckets[a];answers[q].update(values);epoch_touch+=len(values)
                epoch_probes+=min(len(selected),len(added_buckets))
        else:
            for a,values in added_buckets.items():
                epoch_probes+=1
                for q in subscribers.get(a,()):
                    answers[q].update(values);epoch_touch+=len(values)
            if method=='shared_inverted_two_stage': change_lists()
        lists=[set(x) for x in new_lists]
        update_ms=(time.process_time_ns()-start)/1e6
        start=time.process_time_ns()
        roots=[commitment(result,epoch,q,hashes) for q,result in enumerate(answers)]
        auth=(time.process_time_ns()-start)/1e6;auth_ms+=auth
        start=time.process_time_ns()
        for i in range(cut,end): oracle_index[events[i][0]].append(i)
        gold=[{i for a in selected for i in oracle_index.get(a,())} for selected in new_lists]
        assert gold==answers,(method,epoch)
        assert roots==[commitment(result,epoch,q,hashes) for q,result in enumerate(gold)]
        oracle_ms+=(time.process_time_ns()-start)/1e6
        touched+=epoch_touch;route_probes+=epoch_probes
        epoch_rows.append({'epoch':epoch,'events_seen':end,'update_ms':update_ms,'commitment_ms':auth,'result_events':sum(map(len,answers)),'event_touches':epoch_touch,'routing_probes':epoch_probes,'subscription_links':sum(map(len,lists)),'reverse_links':sum(map(len,subscribers.values())),'reverse_keys':len(subscribers),'result_entries':sum(map(len,answers)),'index_entries':sum(map(len,index.values())),'correct':True})
        cut=end
    return {'init_ms':initialization_ms,'update_ms':sum(r['update_ms'] for r in epoch_rows),'commitment_ms':auth_ms,'total_ms':initialization_ms+sum(r['update_ms']+r['commitment_ms'] for r in epoch_rows),'oracle_ms_excluded':oracle_ms,'event_touches':touched,'routing_probes':route_probes,'peak_reverse_links':max(r['reverse_links'] for r in epoch_rows),'peak_reverse_keys':max(r['reverse_keys'] for r in epoch_rows),'peak_result_entries':max(r['result_entries'] for r in epoch_rows)},epoch_rows
