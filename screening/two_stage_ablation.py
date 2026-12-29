"""Post-hoc fixed two-stage ablation on already-used confirmation data.

The fixed fanout8 was observed in the candidate, not selected on new holdout.
Only action selection is replaced; wire framing and authentication are unchanged.
"""
import csv
import hashlib
import json
from pathlib import Path
import random
import statistics
import time
from unittest.mock import patch

from screening.eager_suite import ROOT, OUT, damage, save_csv
from screening.adaptive_suite import source_hash, summarize
from screening import eager_adaptive_repair as engine
from screening.repair import span


def fixed_actions(pending, trusted, observed_records, n, depths, max_refinements,
                  ratio, codec, rtt_ms, bandwidth):
    return {p: min(8, span(p,n)[1]) if depths[p] < max_refinements and span(p,n)[1] > 1 else 0
            for p in pending}, {'reason':'fixed_two_stage8'}


def gated_actions(pending, trusted, observed_records, n, depths, max_refinements,
                  ratio, codec, rtt_ms, bandwidth):
    initial=sum(1 for p in trusted if p in depths and depths[p]==0)
    if len(pending)/max(1,initial)>=.75:
        return {p:0 for p in pending},{'reason':'fixed_two_stage8_dense_gate'}
    return fixed_actions(pending,trusted,observed_records,n,depths,max_refinements,ratio,codec,rtt_ms,bandwidth)


def self_check():
    args=([512],{512:b'x'},[],32768,{512:0},1,1.,'raw',10,125000)
    assert fixed_actions(*args)[0]=={512:8}
    args=([4096],{4096:b'x'},[],32768,{4096:1},1,1.,'raw',10,125000)
    assert fixed_actions(*args)[0]=={4096:0}
    args=([512,513,514],{p:b'x' for p in (512,513,514,515)},[],32768,{p:0 for p in (512,513,514,515)},1,1.,'raw',10,125000)
    assert gated_actions(*args)[0]=={512:0,513:0,514:0}


def main():
    self_check()
    frozen=json.loads((OUT/'confirmation-frozen.json').read_text())
    assert source_hash(ROOT/'screening/eager_adaptive_repair.py')==frozen['candidate_engine_sha256']
    data=ROOT/'data/raw/hop-finalDistribution.csv';assert source_hash(data)==frozen['source_sha256']
    with data.open() as f:
        reader=csv.DictReader(f);fields=reader.fieldnames
        rows=[json.dumps([r[k] for k in fields],separators=(',',':')).encode() for r in reader]
    order=list(range(len(rows)));random.Random(20261106).shuffle(order)
    records=[rows[i] for i in order[90112:122880]]
    modes=['clean','sparse1','sparse8','burst8','rate001','burst256','dense25']
    policies={'adaptive':None,'fixed_two_stage8':fixed_actions,'fixed_two_stage8_dense_gate':gated_actions}
    raw=[];summary=[]
    for seed in (151,163,179):
        for mode in modes:
            corrupted,count=damage(records,mode,seed)
            for name,bw,rtt in frozen['networks']:
                samples={p:[] for p in policies}
                for repeat in range(3):
                    sequence=list(policies);random.Random(f'{seed}:{mode}:{name}:{repeat}').shuffle(sequence)
                    for policy in sequence:
                        callback=policies[policy]
                        kwargs=dict(initial_width=64,codec='zstd',rtt_ms=rtt,bandwidth_bytes_s=bw,max_refinements=1)
                        if callback is None:
                            result=engine.run_case(records,corrupted,**kwargs)
                        else:
                            with patch.object(engine,'choose_actions',callback):
                                result=engine.run_case(records,corrupted,**kwargs)
                        row=summarize(result)
                        row.update(seed=seed,mode=mode,network=name,policy=policy,repeat=repeat,injected_faults=count)
                        raw.append(row);samples[policy].append(row)
                for policy,measured in samples.items():
                    row=dict(measured[0])
                    for metric in ('cpu_ms','policy_ms','construction_ms','encoding_ms'):
                        row[metric]=statistics.median(x[metric] for x in measured)
                    for metric in ('total_bytes','rounds','replaced_records','diagnosed_nodes'):
                        assert len({x[metric] for x in measured})==1
                    reference=samples['adaptive'][0]
                    row['same_wire_as_adaptive']=(row['total_bytes']==reference['total_bytes'] and row['rounds']==reference['rounds'])
                    row['modeled_ms']=row['cpu_ms']+row['total_bytes']*1000/bw+row['rounds']*rtt
                    row['timing_repeats']=3;row.pop('repeat',None);summary.append(row)
            print('DONE ABLATION',seed,mode,flush=True)
        save_csv(ROOT/'results/two-stage-ablation.csv',summary)
        save_csv(ROOT/'results/two-stage-ablation-repeats.csv',raw)
    metadata={'created_unix':time.time(),'engine_sha256':source_hash(ROOT/'screening/eager_adaptive_repair.py'),
              'script_sha256':source_hash(Path(__file__)),'seeds':[151,163,179],'modes':modes,
              'networks':frozen['networks'],'initial_width':64,'fanout':8,'max_refinements':1,'dense_gate_fraction':.75,
              'protocol_runs':len(raw),'summary_rows':len(summary),'is_new_holdout':False,
              'scope':'Post-hoc ablation; fanout8 chosen from observed candidate path. Only choose_actions monkey-patched, all authentication and framing reused. Synthetic faults; network modeled.'}
    (ROOT/'results/two-stage-ablation-metadata.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print(json.dumps(metadata),flush=True)


if __name__=='__main__':main()
