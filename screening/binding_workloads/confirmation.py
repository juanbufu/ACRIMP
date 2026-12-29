"""New query seeds + strictly invertible alternative shard layout on identical logical records."""
from dataclasses import replace
from . import bench, schedules
from screening.daily_binding import replay

SEEDS = (211, 307, 401)
CONFIGS = {
    "point": ("points", 65535),
    "incremental": ("incremental", 1),
    "refetch": ("refetch", 1),
    "batch_2": ("q_threshold", 2),
    "batch_8": ("q_threshold", 8),
    "batch_32": ("q_threshold", 32),
    "rent_25": ("rent", 25),
}

def rotate(key):
    return key[1:] + key[:1]

def relayout(rows):
    return [replace(r,q=tuple(rotate(k) for k in r.q),
                    writes=tuple((rotate(k),v) for k,v in r.writes)) for r in rows]

def main():
    initial,src=replay.inputs()
    snapshot=bench.split_state(initial,src)
    permuted={rotate(k):v for k,v in snapshot.items()}
    assert len(snapshot)==len(permuted)
    totals=[]
    for seed in SEEDS:
        rows=[r for r in schedules.make_schedule(initial,src,'mixed16',seed) if r.b>=replay.SPLIT]
        other=relayout(rows)
        for row,new in zip(rows,other):
            assert row.truth==new.truth and row.version()==new.version()
            assert tuple(k[-1:]+k[:-1] for k in new.q)==row.q
        for label,data,plan in [('aligned',snapshot,rows),('second-byte',permuted,other)]:
            for rep in range(3):
                measured,_,_=bench.one(data,plan,CONFIGS,rep)
                for m in measured:m.update(layout=label,seed=seed)
                totals.extend(measured)
            bench.write_csv(bench.OUT/'confirmation.csv',totals)
            print(seed,label,len(plan),flush=True)
if __name__=='__main__':main()
