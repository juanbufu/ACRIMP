"""Author Merkle proofs over the published monthly benchmark's identical shard roots.

Transport adapters only: losslessly encode author-generated proof-stream objects
using known types/paths, the independently recovered point root, and bounded
client caches. The author verifier receives the reconstructed proof and checked
checkpoint. It cannot access the publisher's directory or the sender mirror.
"""
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack
from screening.daily_binding import auth, replay as r
from screening.binding_workloads import adaptive_directory as directory
from screening.binding_workloads import compact_audit as compact, hybrid_engine as engine, page4k_index as ix, policies

LEAF=b'L_s_'
PAIR=b'R_34_s_'
ST=b's_'
HEAD=b'R_36_L_s_'
BUF='authentikit-buffer'
SPECIAL='authentikit-retrieve'

def leaf(d):
    return LEAF + d

def pair(a,b):
    return PAIR + a + ST + b

def unpack_pair(obj):
    if len(obj)!=73 or obj[:7]!=PAIR or obj[39:41]!=ST:
        raise ValueError('invalid author branch serialization')
    return obj[7:39],obj[41:]

def specialized_parts(raw):
    """Fixed depth eight: eight bottom-up sibling fields and the shard-root leaf."""
    rd=r.Reader(raw)
    if rd.take(len(HEAD))!=HEAD:
        raise ValueError('invalid author retrieve header')
    value=rd.take(32)
    words=[]
    for i in range(8):
        if rd.take(2)!=ST or rd.take(7 if i<7 else 4)!=(PAIR if i<7 else LEAF):
            raise ValueError('invalid author retrieve nesting')
        words.append(rd.take(32))
    rd.done()
    return value, words

def specialized_raw(value,words):
    return HEAD+value+b''.join(ST+(PAIR if i<7 else LEAF)+word for i,word in enumerate(words))

def route(shard, value, words, positions):
    n=256+shard
    current=sha256(leaf(value)).digest()
    positions[n]=current
    for other in words:
        positions[n^1]=other
        a,b=(other,current) if n&1 else (current,other)
        current=sha256(pair(a,b)).digest()
        n//=2
        positions[n]=current

def pack_paths(shards, known, proofs, positions):
    out=[]
    for shard,proof in zip(shards,proofs,strict=True):
        value,words=specialized_parts(proof)
        if value!=known[shard]: raise ValueError('point does not match authored leaf')
        mask=0; raw=[]
        for i,word in enumerate(words):
            if positions[((256+shard)>>i)^1]!=word:
                mask|=1<<i
                raw.append(word)
        out.append(bytes([mask])+b''.join(raw))
        route(shard,value,words,positions)
    return b''.join(out)

def unpack_paths(shards,known,rd,positions):
    proofs=[]
    for shard in shards:
        mask=rd.take(1)[0]; words=[]
        for i in range(8):
            w=rd.take(32) if mask & (1<<i) else positions[((256+shard)>>i)^1]
            if w is None: raise ValueError('uncached sibling')
            words.append(w)
        proofs.append(specialized_raw(known[shard], words))
        route(shard,known[shard],words,positions)
    rd.done()
    return proofs

def pack_buffer(shards,known,proofs,memo):
    # Author's unauth already omits projections by hash; repeated child
    # digests inside NEW projections can still use the ordinary transport cache.
    out=[]; ids={d:i for i,d in enumerate(known[s] for s in shards)}
    for obj in proofs:
        if len(obj)==36 and obj.startswith(LEAF):
            i=ids[obj[4:]]
            out.append(b'L'+(bytes([i]) if len(shards)>1 else b''))
        else:
            out.append(b'B'+compact.pack_hashes(unpack_pair(obj), memo))
    return b''.join(out)

def unpack_buffer(shards,known,rd,memo):
    proofs=[]
    while rd.pos<len(rd.data):
        kind=rd.take(1)
        if kind==b'L':
            i=rd.take(1)[0] if len(shards)>1 else 0
            if i>=len(shards): raise ValueError('invalid shard-root reference')
            proofs.append(leaf(known[shards[i]]))
        elif kind==b'B':
            raw=compact.unpack_hashes(rd,2,memo)
            proofs.append(pair(raw[:32],raw[32:]))
        else: raise ValueError('bad projection type')
    rd.done()
    return proofs

class NativeIndex(ix.Index):
    def __init__(self,mapping,native):
        super().__init__(mapping)
        self.native=native
        # Keep only common page and shard levels; native code maintains the
        # sole upper commitment after initialization, including on every edit.
        self.levels=self.levels[:5]
        self.top=self.levels[4:]
        self.native_root=native.initialize(self.top[0])
    @property
    def root(self):return self.native_root
    def update(self,edits):
        super().update(edits)
        self.native_root=self.native.update({k[0]:self.shard_root(k[0]) for k,v in edits})

class NativeMemo(directory.Memo):
    def __init__(self, arm, native, session):
        super().__init__('compact-frontier')
        self.arm,self.native,self.session=arm,native,session
        # Parent tree slots hold 32B raw *common shard roots* for opened
        # leaves (common code), and separate native hashes for transport paths.
        self.pos=[None]*512 if arm==SPECIAL else []
    def cost(self):
        import sys
        # Bounded, conservatively include maximum live position slots,
        # both serialized node caches and the native generic session cap.
        return super().cost()+sys.getsizeof(self.pos)+(511*sys.getsizeof(bytes(32)) if self.arm==SPECIAL else 0)
    def encode(self,raw,point=False,dry=False):
        if point:return r.NodeMemo.encode(self,raw,point=True,dry=dry)
        shards=self.scopes; known={s:self.tree[256+s] for s in shards}
        if self.arm==SPECIAL:
            proofs=self.native.prove(shards)
            packed=pack_paths(shards,known,proofs,self.pos)
        else:
            proofs=self.native.prove_buf(self.session,shards,self.available)
            packed=pack_buffer(shards,known,proofs,self)
        self.native.raw_B+=sum(map(len,proofs))
        self.native.top_B+=len(packed)
        return packed
    def decode(self,raw):
        if not self.top_pending:return r.NodeMemo.decode(self,raw)
        self.top_pending=False
        return self,raw

def verify_top(root,groups,staged):
    memo,raw=staged
    shards=tuple(groups); known={s:bytes(memo.tree[256+s]) for s in shards}
    rd=r.Reader(raw)
    if memo.arm==SPECIAL:
        proofs=unpack_paths(shards,known,rd,memo.pos)
        leaves=memo.native.verify(root,shards,proofs)
    else:
        proofs=unpack_buffer(shards,known,rd,memo)
        leaves=memo.native.verify_buf(memo.session,root,shards,proofs,memo.available)
    return dict(zip(shards,leaves,strict=True))

def bindings(arm,native):
    seq=0
    def clients(*_):
        nonlocal seq
        seq+=1
        client=policies.make_client('points',65535)
        old=client.memo.cost()
        client.memo=NativeMemo(arm,native,seq)
        sender=NativeMemo(arm,native,seq)
        client.size+=client.memo.cost()-old
        client.peak=client.size
        client.memo.available=sender.available=r.LIMIT-engine.ROUTE_STORAGE-client.size
        native.available=sender.available
        return client,sender
    stack=ExitStack()
    stack.enter_context(patch.object(engine,'paper_pickle_bench',SimpleNamespace(clients=clients)))
    stack.enter_context(patch.object(auth,'verify_top',verify_top))
    return stack
