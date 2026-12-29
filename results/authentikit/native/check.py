"""Meaningful native checks: stale roots, wrong path, mutation, bounded warm reuse."""
from hashlib import sha256
from bridge import Native

def rejected(call):
    try: call()
    except ValueError: return
    raise AssertionError('invalid proof accepted')

def run(buf):
    n=Native(buffered=buf, buf_cap=5000)
    vals=[sha256(bytes([i])).digest() for i in range(256)]
    root=n.initialize(vals)
    shards=[11,137]
    def prove(sid,ks):
        return n.prove_buf(sid,ks) if buf else n.prove(ks)
    def verify(sid,h,ks,ps):
        return n.verify_buf(sid,h,ks,ps) if buf else n.verify(h,ks,ps)
    proofs=prove(1,shards)
    assert verify(1,root,shards,proofs)==[vals[k] for k in shards]
    if buf:
        # No durable state from another caller.
        rejected(lambda:verify(123,root,shards,[]))
        n.reset_buf(1)
    bad=list(proofs); bad[-1]=bad[-1][:-1]+bytes([bad[-1][-1]^1])
    rejected(lambda:verify(2,root,shards,bad))
    rejected(lambda:verify(3,root,[11,136],proofs))
    new=sha256(b'updated leaf').digest()
    root2=n.update({11:new})
    rejected(lambda:verify(4,root2,shards,proofs))
    proofs2=prove(5,shards)
    assert verify(5,root2,shards,proofs2)==[new,vals[137]]
    if buf:
        # Small limit intentionally forces eviction; opposite endpoint must derive
        # the same FIFO schedule without using the other endpoint's cache.
        for i in range(40):
            proof=prove(9,[i])
            assert verify(9,root2,[i],proof)==[new if i==11 else vals[i]]
        assert n.evictions>0 and n.peak_buf_B<=5000
        n.reset_buf(9)
        p=prove(9,[1]); assert verify(9,root2,[1],p)==[vals[1]]
        q=prove(9,[1]); assert verify(9,root2,[1],q)==[vals[1]]
    print('buffered' if buf else 'specialized', 'accepted valid; rejected tamper, other path, stale root')
    n.close()
    return root,root2
if __name__=='__main__':
    assert run(False)==run(True)
