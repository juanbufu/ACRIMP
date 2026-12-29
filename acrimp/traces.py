"""Deterministic synthetic query/update workloads on real Hop row indices."""
import argparse, hashlib, json, random
from pathlib import Path


def generate(n, name, seed, batches=96, batch_size=16):
    if n < batch_size or name not in {'uniform', 'bundles', 'drift', 'updates'}:
        raise ValueError('invalid workload')
    rng = random.Random(seed)
    def bundles():
        # Six disjoint-ish regions, four overlapping batches each. Allocation is
        # workload generation, never future information available to a selector.
        result = []
        width = min(64, n)
        for _ in range(6):
            start = rng.randrange(n - width + 1)
            for _ in range(4):
                result.append(sorted(rng.sample(range(start, start + width), batch_size)))
        return result
    first, second = bundles(), bundles()
    rows=[]
    for i in range(batches):
        if name == 'uniform':
            row=sorted(rng.sample(range(n),batch_size))
        else:
            bank = second if name == 'drift' and i >= batches//2 else first
            # Zipf-like but bounded, shared schedule across every method.
            choice = rng.choices(range(len(bank)), weights=[1/(j+1) for j in range(len(bank))])[0]
            row=list(bank[choice])
        rows.append(row)
    updates={}
    if name == 'updates':
        seen=sorted(set(x for batch in first for x in batch))
        for i in range(16,batches,16):
            # Changes are artificial amount increments, not Hop distribution history.
            updates[str(i)] = sorted(rng.sample(seen, min(8,len(seen))))
    return {'name':name,'seed':seed,'record_count':n,'batch_size':batch_size,
            'provenance':'Synthetic reproducible query indices; updates are synthetic +1 reward-unit edits. Real records, experimental tree/root.',
            'batches':rows,'updates':updates}


def main():
    p=argparse.ArgumentParser();p.add_argument('--data',required=True);p.add_argument('--output',required=True)
    p.add_argument('--batches',type=int,default=96);p.add_argument('--batch-size',type=int,default=16)
    p.add_argument('--seeds',type=int,nargs='+',default=[17,29]);a=p.parse_args()
    import csv
    with open(a.data,newline='') as f:n=sum(1 for _ in csv.DictReader(f))
    digest=hashlib.sha256(Path(a.data).read_bytes()).hexdigest()
    out=Path(a.output);out.mkdir(parents=True,exist_ok=True)
    for seed in a.seeds:
        for name in ['uniform','bundles','drift','updates']:
            obj=generate(n,name,seed,a.batches,a.batch_size);obj['input_sha256']=digest
            (out/f'{name}-{seed}.json').write_text(json.dumps(obj,indent=2)+'\n')
    print(f'{n} real records; {len(a.seeds)*4} deterministic traces')

if __name__=='__main__':main()
