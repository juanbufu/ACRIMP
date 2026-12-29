"""Control IPC, not billed as network traffic. Runtime is the authors' OCaml code."""
import itertools
import os
from pathlib import Path
import struct
import subprocess

U16 = struct.Struct('>H')
U32 = struct.Struct('>I')
HEAD = struct.Struct('>BII')
ENTRY = 224
SESSION = 256
DEFAULT_CAP = 768 * 1024

def _raw_paths(shards):
    s = bytes(shards)
    if not 0 < len(s) <= 256: raise ValueError('invalid shard list')
    return U16.pack(len(s)) + s

def _frame(b):
    return U32.pack(len(b)) + b

def _unframe(b):
    p, out = 0, []
    while p < len(b):
        n, = U32.unpack_from(b, p); p += 4
        if p+n > len(b): raise ValueError('truncated control output')
        out.append(b[p:p+n]); p+=n
    return out

class Native:
    def __init__(self, buffered=False, buf_cap=DEFAULT_CAP):
        self.p = subprocess.Popen([os.environ.get('AUTHENTIKIT_EXE', str(Path(__file__).parent / '.build/bridge'))],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.buffered, self.buf_cap = buffered,buf_cap
        self.entries={}; self.rx_entries={}; self.evictions=0; self.peak_buf_B=0
        self.cpu_ns=self.last_cpu_ns=0

    def _call(self,cmd):
        self.p.stdin.write(cmd)
        self.p.stdin.flush()
        header = self.p.stdout.read(HEAD.size)
        if len(header)!=HEAD.size: raise RuntimeError('native verifier exited')
        ok,us,n = HEAD.unpack(header); data = self.p.stdout.read(n)
        self.last_cpu_ns=1000*us; self.cpu_ns+=self.last_cpu_ns
        if len(data)!=n: raise RuntimeError('short native response')
        if not ok: raise ValueError('native verifier rejected')
        return data

    def initialize(self, leaves, buffered=None):
        if buffered is not None: self.buffered=buffered
        raw=list(leaves)
        if len(raw)!=256 or any(len(v)!=32 for v in raw): raise ValueError('invalid shard vector')
        self.entries.clear(); self.rx_entries.clear()
        return self._call((b'B' if self.buffered else b'I')+b''.join(raw))

    def update(self, changes):
        pairs=list(changes.items() if hasattr(changes,'items') else changes)
        if any(len(v)!=32 for _,v in pairs): raise ValueError('invalid shard digest')
        return self._call(b'U'+U16.pack(len(pairs))+b''.join(bytes([k])+v for k,v in pairs))

    def prove(self, shards):
        return _unframe(self._call(b'P'+_raw_paths(shards)))

    def verify(self, root, shards, proofs):
        return self._verify(b'V',root,shards,proofs)

    def _verify(self, op, root, shards, proofs):
        if len(root)!=32: raise ValueError('invalid checkpoint')
        if isinstance(proofs,bytes): raise ValueError('expected proof list')
        raw=self._call(op+root+_raw_paths(shards)+U16.pack(len(proofs))+b''.join(map(_frame,proofs)))
        if len(raw)%32: raise ValueError('malformed native leaves')
        return [raw[i:i+32] for i in range(0,len(raw),32)]

    def buf_bytes(self, session_id):
        n=self.entries.get(session_id,0)
        return SESSION+ENTRY*n if n else 0

    def _trim(self, n, shards, available):
        cap=self.buf_cap if available is None else int(available)
        max_entries=(cap-SESSION)//ENTRY
        worst=min(511,9*len(shards))
        if n+worst<=max_entries: return 0
        nodes={k for s in shards for k in itertools.accumulate(range(8),lambda i,_:i//2,initial=256+s)}
        if len(nodes)>max_entries: raise ValueError('buffer cap too small for query')
        return max(0,n+len(nodes)-max_entries)

    def prove_buf(self, session_id, shards, available=None):
        if not self.buffered: raise ValueError('buffered native instance required')
        shards=tuple(shards); old=self.entries.get(session_id,0)
        trim=self._trim(old,shards,available)
        proofs=_unframe(self._call(b'G'+U32.pack(session_id)+U32.pack(trim)+_raw_paths(shards)))
        self.entries[session_id]=old-trim+len(proofs); self.evictions+=trim
        self.peak_buf_B=max(self.peak_buf_B,self.buf_bytes(session_id))
        assert self.buf_bytes(session_id)<=(self.buf_cap if available is None else available)
        return proofs

    def verify_buf(self,session_id,root,shards,proofs,available=None):
        shards=tuple(shards); old=self.rx_entries.get(session_id,0)
        trim=self._trim(old,shards,available)
        values=self._verify(b'W'+U32.pack(session_id)+U32.pack(trim),root,shards,proofs)
        self.rx_entries[session_id]=old-trim+len(proofs)
        return values

    def reset_buf(self,session_id):
        self._call(b'R'+U32.pack(session_id)); self.entries.pop(session_id,None);self.rx_entries.pop(session_id,None)

    def drop_all_buf(self):
        self._call(b'D');self.entries.clear();self.rx_entries.clear()

    def close(self):
        if self.p.stdin and not self.p.stdin.closed:
            self.p.stdin.close(); self.p.stdout.close()
            if self.p.wait()!=0: raise RuntimeError('native worker failure')
