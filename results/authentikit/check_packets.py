"""Check integration, not just the primitive: corrupt a packed witness before reception."""
from unittest.mock import patch
from contextlib import closing
from hashlib import sha256

import adapter as ad
from native.bridge import Native
from screening.daily_binding import replay as r
from screening.binding_workloads import page4k_index as ix, hybrid_engine as engine

def exercise(arm):
    key=sha256(b'claimed present').digest()[:20]
    absent=key[:4]+b'\0'*16
    mapping={key:912}
    for damage in (None,'point','directory'):
        with closing(Native(buffered=arm==ad.BUF)) as native, ix.codec(), ad.bindings(arm,native):
            state=ad.NativeIndex(mapping,native)
            row=r.Row(1,0,0,'','query',(key,absent),(),(912,0))
            native.raw_B=native.top_B=0
            original=ad.NativeMemo.encode
            def encode(m,raw,point=False,dry=False):
                pkt=original(m,raw,point,dry)
                if (point and damage=='point') or (not point and damage=='directory'):
                    if damage=='point':return pkt[:-1]+bytes([pkt[-1]^1])
                    # Mutate a non-selector digest inside the first, cold proof.
                    pos=2 if arm==ad.BUF else 1
                    return pkt[:pos]+bytes([pkt[pos]^1])+pkt[pos+1:]
                return pkt
            with patch.object(ad.NativeMemo,'encode',encode):
                try:
                    engine.Session('rent').query(row,state,engine.PriceBook(mapping,False,False),r.DOMAIN)
                except ValueError:
                    if damage is None:raise
                else:
                    if damage is not None:raise AssertionError('forgery passed: '+damage)
    print(arm+': correct presence/absence accepted, altered point and directory proofs rejected')
if __name__=='__main__':
    for arm in (ad.SPECIAL,ad.BUF):exercise(arm)
