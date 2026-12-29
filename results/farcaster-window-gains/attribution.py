"""Measure paid-send cohorts and single-receive packet interventions in the frozen trace."""
import csv
import gzip
import json
from collections import defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from screening.binding_workloads import adaptive_fused, fresh72_replay as fresh, fresh72_reuse, page4k_index, paper_pickle_bench


def read(name):
    with gzip.open(fresh.OUT / name, 'rt') as f:
        return list(csv.DictReader(f))


def write(name, rows):
    with (HERE / ('attribution-' + name + '.csv')).open('w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def audit():
    queries = {}
    for row in read('reuse-queries.csv.gz'):
        q = int(row['seq'])
        deep, leaf, delta = (int(row[x]) for x in ('deep_B','leaf_B','leaf_minus_deep_B'))
        assert delta == leaf-deep
        queries[q] = (deep,leaf,delta,row['position'])
    assert list(queries)==list(range(1,36532))
    # Compare the independently measured performance run, including its zero-based ordinal.
    for row in read('controls-0-queries.csv.gz'):
        if row['arm'] in ('compact-deep','compact-leaf'):
            q = int(row['seq'])+1
            assert row['position']==queries[q][3]
            index = 0 if row['arm']=='compact-deep' else 1
            assert int(row['request_B'])+int(row['reply_B'])==queries[q][index]
    sent, used = defaultdict(list), defaultdict(list)
    for row in read('reuse-nodes.csv.gz'):
        for k in ('seq','first_direct','group_shadow_B','group_size','leaf_already_has','same_epoch_at_end','node'):
            row[k]=int(row[k])
        assert row['pos']==queries[row['seq']][3]
        sent[row['seq']].append(row)
        if row['first_direct']:
            assert row['first_direct']>row['seq']
            used[row['first_direct']].append(row)
    paid={q for q in sent if queries[q][2]<0}

    # Validate the measured deep packet length at each first use. Perturb a shadow copy
    # of the sender only. No intervention affects a later packet in the live session.
    results = {}
    individual = defaultdict(dict)
    mapping, events = fresh.load_trace(fresh.INPUT)
    state = page4k_index.Index(mapping)
    sessions={}
    seq=0
    with page4k_index.codec():
        for row,who,edits in events:
            if edits:
                state.update(edits)
                continue
            seq+=1
            assert row.version().hex()==queries[seq][3]
            if who not in sessions:
                sessions[who]=paper_pickle_bench.clients('compact-deep',None)
            client,sender=sessions[who]
            standard=sender.encode
            group=used.get(seq,())
            if group:
                def capture(raw, point=False, dry=False):
                    if point:
                        return standard(raw, point, dry)
                    wire=lambda nodes:fresh72_reuse.missing_digest_wire(sender,nodes)
                    ids=[a['node'] for a in group]
                    assert len(set(ids))==len(group) and all(a['caller']==who.hex() for a in group)
                    base=wire(())
                    intact=wire(ids)-base
                    assert all(a['group_shadow_B']==intact and a['group_size']==len(group) for a in group)
                    paid_ids=[a['node'] for a in group if a['seq'] in paid]
                    other_ids=[a['node'] for a in group if a['seq'] not in paid]
                    own=wire(paid_ids)-base
                    other=wire(other_ids)-base
                    sources=sorted({a['seq'] for a in group})
                    for source in sources:
                        subset=[a['node'] for a in group if a['seq']==source]
                        individual[seq][source]=wire(subset)-base
                    assert seq not in results
                    results[seq]=dict(receive=seq,position=queries[seq][3],caller=who.hex(),
                        nodes=len(ids),paid_nodes=len(paid_ids),source_count=len(sources),
                        paid_sources=sum(x in paid for x in sources),sources=' '.join(map(str,sources)),
                        source_cost_group='none-paid' if not paid_ids else 'all-paid' if not other_ids else 'mixed',
                        all_erase_B=intact,paid_erase_B=own,other_erase_B=other,
                        interaction_B=intact-own-other,leaf_minus_deep_B=queries[seq][2])
                    packet=standard(raw,point,dry)
                    assert len(packet)==base
                    return packet
                sender.encode=capture
            try:
                state.sender,sender.state=sender,state
                client.memo.begin(row.q)
                r=adaptive_fused.execute(row,client,sender,state,{})
                assert r['request_B']+r['reply_B']==queries[seq][0]
            finally:
                if group:del sender.encode
    assert seq==36531 and set(results)==set(used)
    write('receivers',list(results.values()))

    sources=[]
    for q,assets in sent.items():
        groups=sorted({a['first_direct'] for a in assets if a['first_direct']})
        delta=queries[q][2]
        solo=(len(assets)==1 and len(groups)==1 and len(used[groups[0]])==1
            and used[groups[0]][0]['leaf_already_has']==0)
        sources.append(dict(send=q,position=queries[q][3],caller=assets[0]['caller'],
            upfront_status='extra' if delta<0 else 'saving' if delta>0 else 'tie',
            upfront_extra_B=max(0,-delta),upfront_leaf_minus_deep_B=delta,
            nodes=len(assets),used_nodes=sum(bool(a['first_direct']) for a in assets),
            never_direct=sum(not a['first_direct'] for a in assets),
            never_same_epoch_at_end=sum(not a['first_direct'] and a['same_epoch_at_end'] for a in assets),
            first_use_receivers=len(groups),receivers=' '.join(map(str,groups)),
            solo_hit=int(solo),
            single_source_erase_B=sum(individual[g][q] for g in groups),
            target_leaf_minus_deep_B=sum(queries[g][2] for g in groups)))
    write('sources',sources)
    strata=[]
    for status in ('extra','tie','saving'):
        for reused in (False,True):
            cohort=[r for r in sources if r['upfront_status']==status and bool(r['used_nodes'])==reused]
            strata.append(dict(status=status,direct=reused,sends=len(cohort),**{
                k:sum(r[k] for r in cohort) for k in ('nodes','used_nodes','never_direct',
                'never_same_epoch_at_end','upfront_leaf_minus_deep_B')}))
    write('cohorts',strata)
    extra=[s for s in sources if s['upfront_status']=='extra']
    solo=[s for s in extra if s['solo_hit']]
    def sumcol(rows,key):
        return sum(r[key] for r in rows)
    grouped={}
    for k in ('all-paid','mixed','none-paid'):
        rs=[v for v in results.values() if v['source_cost_group']==k]
        grouped[k]={'targets':len(rs),**{j:sumcol(rs,j) for j in ('nodes','paid_nodes','all_erase_B',
            'paid_erase_B','other_erase_B','interaction_B','leaf_minus_deep_B')}}
    summary={'queries':seq,'all_delta_B':sum(v[2] for v in queries.values()),
        'all_extra_queries':sum(v[2]<0 for v in queries.values()),
        'all_extra_B':-sum(min(0,v[2]) for v in queries.values()),
        'nonselection_extra':{q:-v[2] for q,v in queries.items() if v[2]<0 and q not in sent},
        'cohorts':strata,'receiver_partition':grouped,
        'paid_erase_B_across_distinct_targets':sumcol(results.values(),'paid_erase_B'),
        'paid_single_origin_singleton':{'paid_sources':len(solo),'upfront_extra_B':sumcol(solo,'upfront_extra_B'),
            'target_single_digest_erase_B':sumcol(solo,'single_source_erase_B'),
            'target_actual_delta_B':sumcol(solo,'target_leaf_minus_deep_B'),
            'erasures_strictly_above_upfront':sum(s['single_source_erase_B']>s['upfront_extra_B'] for s in solo),
            'target_savings_strictly_above_upfront':sum(s['target_leaf_minus_deep_B']>s['upfront_extra_B'] for s in solo),
            'source_target_overlap':len({s['send'] for s in solo}&{int(s['receivers']) for s in solo})}}
    assert (len(sources),sumcol(sources,'nodes'),sumcol(sources,'used_nodes'),len(results))==(5636,5734,1301,736)
    assert sumcol(results.values(),'all_erase_B')==43080
    assert sumcol(extra,'upfront_extra_B')==1344 and summary['all_delta_B']==89464
    (HERE/'attribution-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':
    audit()
