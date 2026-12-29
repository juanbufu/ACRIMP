"""External workload check using unchanged historical query frames with the same transport."""
from . import bench, policies
from screening.daily_binding import replay

def main():
    initial,rows=replay.inputs()
    dev=[r for r in rows if r.b<replay.SPLIT]
    test=[r for r in rows if r.b>=replay.SPLIT]
    snapshot=bench.split_state(initial,rows)
    fitted,_,_=bench.one(initial,dev,bench.ALL_CONFIGS)
    winners={}
    for family in policies.TUNINGS:
        winner=min((r for r in fitted if r['family']==family),key=lambda r:(r['bytes'],-r['param']))
        winners[family]=(family,winner['param'])
    winners['fixed-eight']=('q_threshold',8)
    measured=[]
    for rep in range(3):
        costs,_,_=bench.one(snapshot,test,winners,rep)
        measured.extend(costs)
    bench.write_csv(bench.OUT/'natural.csv',measured)
    print([(r['strategy'],r['param'],r['bytes']) for r in measured if r['rep']==0])
if __name__=='__main__':main()
