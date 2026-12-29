"""One verified counterfactual trajectory for every paid source; resume the original deep policy on future queries."""
import copy
import csv
from collections import defaultdict
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from screening.binding_workloads import adaptive_fused, fresh72_replay as fresh, page4k_index, paper_pickle_bench
import attribution

def compare_state(base, fork):
    client, sender=base
    alt, other=fork
    if sender.tree!=other.tree or client.memo.tree!=alt.memo.tree:
        return False
    assert vars(client.memo)==vars(alt.memo)
    assert {k:v for k,v in vars(client).items() if k!='memo'}=={k:v for k,v in vars(alt).items() if k!='memo'}
    for k in vars(sender):
        if k=='state':
            assert sender.state is other.state
        elif k=='answer_mirror':
            assert vars(sender.answer_mirror)==vars(other.answer_mirror)
        else:
            assert getattr(sender,k)==getattr(other,k),k
    return True

def charge(row, state, pair):
    c,s=pair
    state.sender,s.state=s,state
    c.memo.begin(row.q)
    r=adaptive_fused.execute(row,c,s,state,{})
    return r['request_B']+r['reply_B']

def main():
    with (HERE/'attribution-sources.csv').open() as f:
        paid={int(r['send']):r for r in csv.DictReader(f) if r['upfront_status']=='extra'}
    observed={int(r['seq']):int(r['deep_B']) for r in attribution.read('reuse-queries.csv.gz')}
    mapping,events=fresh.load_trace(fresh.INPUT)
    state=page4k_index.Index(mapping)
    sessions={};forks=defaultdict(dict);out={}
    seq=0
    with page4k_index.codec():
        for row,who,edits in events:
            if edits:
                state.update(edits)
                continue
            seq+=1
            if who not in sessions:sessions[who]=paper_pickle_bench.clients('compact-deep',None)
            original=sessions[who]
            active=forks[who]
            if seq in paid:
                # Shared immutable query position and server index; clone all per-session state.
                active[seq]=copy.deepcopy(original,{id(state):state})
                out[seq]=dict(send=seq,caller=who.hex(),used_nodes=int(paid[seq]['used_nodes']),
                    actual_upfront_extra_B=int(paid[seq]['upfront_extra_B']),fork_queries=0,
                    suppressed_minus_actual_at_send_B=0,suppressed_minus_actual_later_B=0,
                    suppressed_minus_actual_whole_B=0,coalesced=0,last_different_packet=0)
            actual=charge(row,state,original)
            assert actual==observed[seq]
            for origin,branch in list(active.items()):
                s=branch[1]
                if origin==seq:s.mode='leaf'
                alternative=charge(row,state,branch)
                s.mode='deep'
                diff=alternative-actual
                stat=out[origin]
                stat['fork_queries']+=1
                stat['suppressed_minus_actual_at_send_B' if seq==origin else 'suppressed_minus_actual_later_B']+=diff
                stat['suppressed_minus_actual_whole_B']+=diff
                if diff:stat['last_different_packet']=seq
                if compare_state(original,branch):
                    stat['coalesced']=seq
                    del active[origin]
    assert set(out)==set(paid)
    for v in out.values():
        assert v['suppressed_minus_actual_whole_B']==v['suppressed_minus_actual_at_send_B']+v['suppressed_minus_actual_later_B']
    attribution.write('forks',list(out.values()))
    print(len(out),'single-choice complete trajectories',sum(v['fork_queries'] for v in out.values()),'verified alternative packets')

if __name__=='__main__':
    main()
