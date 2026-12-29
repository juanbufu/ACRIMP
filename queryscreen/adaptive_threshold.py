"""Fit one boundary-versus-P24 cut on the calibration day, with a cached P24 retained."""
from queryscreen.adaptive_replay import read_cells, measured, next_cache, OUT


def choose_threshold(n,q,slot,denominator):
    return 'boundary' if slot != 'p24' and q * denominator <= n else 'p24'


def fit():
    train = read_cells(OUT/'measurements.csv')['train']
    def cost(denom):
        total=0
        for cells in train.values():
            for horizon in (1,4,12):
                for phase in range(4):
                    slot=None
                    for step in range(horizon):
                        cell=cells[(step+phase)%4]
                        ref=cell['boundary',False]
                        method=choose_threshold(int(ref['n']),int(ref['q']),slot,denom)
                        total+=int(measured(cell,slot,method)['total_bytes'])/horizon
                        slot=next_cache(slot,method)
        return total
    return min((32,64,128,256,512,1024),key=lambda d:(cost(d),abs(d-256)))
