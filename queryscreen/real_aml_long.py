"""Certify the frozen action for full AML windows from exact subset-cardinality bounds."""
import collections
import gzip
import json
import math
from pathlib import Path

from queryscreen.adaptive_rule import CALIBRATION_DIRECTORY, CALIBRATION_N, PREFIX_WIDTH, _gap_entropy
from queryscreen.bootstrap import ROOT
from queryscreen.real_access_bench import observed_menu

OUT=ROOT/'data/raw/real-access/aml-long'
SIG='0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'


def proof_interval(n,q,upper):
    """For every integer N in [n,upper], cap boundary and lower bound all directory scores."""
    bands=[]
    a=n
    scale=1e-8  # conservative padding for numerical evaluation of both inequalities
    while a<=upper:
        b=min(upper,a*5//4)
        # h<=q, L<=h+2*(q-h)<=2q, G=(L+h)/2<=q; G log2(b/G) increases until b/e.
        assert b/math.e>=q
        boundary=(64+57*2*q+35*q*math.log2(b/q))*(1+scale)
        # All terms of gap entropy decrease with increasing population; give the candidate
        # the population of the low endpoint and the lower entropy of the high endpoint.
        bounds={m:max(21,min(a*CALIBRATION_DIRECTORY[bits]/CALIBRATION_N*
                              _gap_entropy(b,bits)/_gap_entropy(CALIBRATION_N,bits),
                              21+a*(bits//8)))*(1-scale) for m,bits in PREFIX_WIDTH.items()}
        bounds.update({f'bloom{bits}':20+math.ceil(a*bits/8) for bits in (8,12,16)})
        assert boundary<min(bounds.values()),(a,b,q,boundary,bounds)
        bands.append(min(bounds.values())-boundary)
        a=b+1
    assert n>=512*q
    return dict(covered_integer_N=[n,upper],bands=len(bands),min_separation_score_bytes=min(bands),
                analytic='boundary',sticky='boundary',threshold='boundary',fixed_boundary='boundary',
                wire_delta_against_threshold=0,wire_delta_against_fixed_boundary=0)


def run():
    aws=json.loads((OUT/'metadata.json').read_text())
    ranges=[]
    history=ROOT/'data/raw/real-access/aml-roaster/history.jsonl'
    for row in map(json.loads,history.read_text().splitlines()):
        groups=collections.defaultdict(list)
        for query in row.get('queries',[]):
            groups[query['from_block'],query['to_block']].append(query['address'])
        for (lo,hi),keys in groups.items():
            if hi-lo+1!=50000:continue
            sample=set();ns=0;parts=[]
            for p in sorted(OUT.glob('sample-*.json.gz')):
                start=int(p.name.split('-')[-1].split('.')[0])
                if not lo<=start<=start+9<=hi:continue
                records=json.load(gzip.open(p))
                for block,_,_,_,_,topics,data in records:
                    assert lo<=block<=hi and start<=block<=start+9 and topics[0]==SIG and len(topics)==3
                    assert len(data)==66
                    sample.add(topics[2][-40:])
                ns+=len(records);parts.append(start)
            # Sum of ALL raw log rows for intersecting complete day partitions is an upper
            # bound for distinct canonical receivers. For omitted calendars 160-bit address
            # space suffices for the mathematical certificate.
            days=sorted((day for day in aws if lo<=day['max_block'] and day['min_block']<=hi),key=lambda d:d['min_block'])
            if days and days[0]['min_block']<=lo and days[-1]['max_block']>=hi:
                assert all(a['max_block']+1==b['min_block'] for a,b in zip(days,days[1:]))
                upper=sum(d['rows'] for d in days);ub='all raw logs in covering AWS daily partitions'
            else:
                upper=2**160;ub='number of possible 160-bit receiver addresses'
            n=len(sample);q=len(set(keys))
            assert all(observed_menu(p,n,q,prev)=='boundary' for p in ('history','threshold','boundary') for prev in (True,False))
            ranges.append(dict(sha=row['sha'],report=row['report'],actual_full_window=[lo,hi],batch_size=row['q'],
                      q_at_these_bounds=q,subset_10block_starts=parts,subset_raw_canonical_rows=ns,distinct_receiver_lower_bound=n,
                      upper_bound_source=ub,**proof_interval(n,q,upper)))
    assert len(ranges)==8
    (OUT/'action-certificate.json').write_text(json.dumps(ranges,indent=2)+'\n')
    print([(r['q_at_these_bounds'],r['distinct_receiver_lower_bound'],r['min_separation_score_bytes']) for r in ranges])


if __name__=='__main__':run()
