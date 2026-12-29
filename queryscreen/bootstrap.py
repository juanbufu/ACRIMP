"""Cold bootstrap with authenticated full keys, short-prefix hints, or ordered gaps."""
import bisect
import gzip
import hashlib
import json
import struct
from pathlib import Path
from acrimp.core import decode_response, verify_response
from queryscreen.paths import RAW_DATA
from queryscreen.recovery_auth import leaf, encode

ROOT = Path(__file__).resolve().parents[1]
DATA = RAW_DATA


def hash_bytes(b):
    return hashlib.sha256(b).hexdigest()


def addr(k):
    return '0x'+k.hex()


def key(a):
    return bytes.fromhex(a[2:])


def packed_keys(values, width):
    """Same flat, front-coded or sorted gap encoding choices for every width."""
    front, gaps, prev, old = bytearray(),bytearray(),bytes(width),0
    for k in values:
        common=0
        while common<width and k[common]==prev[common]:common+=1
        front.append(common);front.extend(k[common:]);prev=k
        number=int.from_bytes(k,'big');gap=number-old;old=number
        if gap<0:raise ValueError('keys must be sorted')
        while gap>=128:
            gaps.append((gap&127)|128);gap>>=7
        gaps.append(gap)
    return min((bytes([mode])+gzip.compress(blob,compresslevel=6,mtime=0) for mode,blob in enumerate((b''.join(values),bytes(front),bytes(gaps)))),key=len)


def unpack_keys(blob,width):
    fmt=blob[0];raw=gzip.decompress(blob[1:]);out=[];i=0;prev=bytes(width)
    if fmt==0:
        if len(raw)%width:raise ValueError('partial key')
        return [raw[i:i+width] for i in range(0,len(raw),width)]
    if fmt==1:
        while i<len(raw):
            n=raw[i];i+=1
            if n>width or i+width-n>len(raw):raise ValueError('invalid prefix code')
            prev=prev[:n]+raw[i:i+width-n];i+=width-n;out.append(prev)
    elif fmt==2:
        old=0
        while i<len(raw):
            gap=0;shift=0
            while True:
                if i>=len(raw) or shift>8*width+7:raise ValueError('invalid gap')
                octet=raw[i];i+=1;gap|=(octet&127)<<shift
                if octet<128:break
                shift+=7
            old+=gap;out.append(old.to_bytes(width,'big'))
    else:raise ValueError('wrong key encoding')
    return out


def bloom_offsets(k,nbytes):
    h=hashlib.sha256(k).digest()
    start=int.from_bytes(h[:8],'big');step=int.from_bytes(h[8:16],'big')|1
    return [(start+j*step)%(8*nbytes) for j in range(8)]


def create_filter(keys):
    buf=bytearray((12*len(keys)+7)//8)
    for k in keys:
        for off in bloom_offsets(k,len(buf)):buf[off//8]|=1<<(off%8)
    return bytes(buf)


def maybe(k,buf):
    return all(buf[off//8]&(1<<(off%8)) for off in bloom_offsets(k,len(buf)))


def boundary_ids(keys, roster):
    ids=set()
    for k in roster:
        i=bisect.bisect_left(keys,k)
        if i<len(keys):ids.add(i)
        if (i==len(keys) or keys[i]!=k) and i>0:ids.add(i-1)
    return sorted(ids)


def check_gaps(n, opened, roster):
    """Nonmembers require two authenticated adjacent positions or an authenticated edge."""
    positions=sorted(opened)
    if any(i<0 or i>=n for i in positions):raise ValueError('position outside source')
    keys=[opened[i][:20] for i in positions]
    if keys!=sorted(set(keys)):raise ValueError('unordered opened leaves')
    for k in roster:
        i=bisect.bisect_left(keys,k)
        if i<len(keys) and keys[i]==k:continue
        left=positions[i-1] if i else -1
        right=positions[i] if i<len(positions) else n
        if right!=left+1:raise ValueError('missing adjacent boundary')


def split_wire(wire):
    fields=[];i=0
    for _ in range(5):
        if i+4>len(wire):raise ValueError('missing field')
        n=struct.unpack_from('>I',wire,i)[0];i+=4
        if i+n>len(wire):raise ValueError('truncated field')
        fields.append(wire[i:i+n]);i+=n
    if i!=len(wire):raise ValueError('extra bytes')
    return fields


def response(fields):
    return b''.join(struct.pack('>I',len(b))+b for b in fields)


def accept(wire,trusted):
    meta,roster_packet,dir_packet,proof_packet,data_packet=split_wire(wire)
    if json.loads(meta)!=trusted:raise ValueError('wrong source anchor')
    roster=unpack_keys(roster_packet,20)
    if roster!=sorted(set(roster)) or hash_bytes(b''.join(roster))!=trusted['list_sha']:raise ValueError('wrong list')
    width=trusted['width']; n=trusted['count']; members=set(roster)
    proof=gzip.decompress(proof_packet)
    opened=decode_response(proof)[2]
    if width==-12:
        bloom=gzip.decompress(dir_packet)
        if len(bloom)!=(n*12+7)//8 or hash_bytes(bloom)!=trusted['dir_sha']:raise ValueError('wrong source filter')
        relevant=[k for k in roster if maybe(k,bloom)]
        expected=sorted(opened)
    elif width:
        directory=unpack_keys(dir_packet,width)
        if len(directory)!=n or hash_bytes(b''.join(directory))!=trusted['dir_sha']:raise ValueError('wrong directory')
        relevant={k[:width] for k in roster}
        expected=[i for i,k in enumerate(directory) if k in relevant]
    else:
        if dir_packet:raise ValueError('extraneous directory')
        expected=sorted(opened)
    verify_response(proof,trusted['base'],bytes.fromhex(trusted['root']),0,expected,{})
    if any(len(v)!=52 for v in opened.values()):raise ValueError('wrong leaf width')
    if width<=0:check_gaps(n,opened,relevant if width==-12 else roster)
    matches={v[:20]:v for v in opened.values() if v[:20] in members}
    buckets=json.loads(gzip.decompress(data_packet))
    if set(buckets)!={addr(k) for k in matches}:raise ValueError('omitted or extra bucket')
    rows={}
    for k,record in matches.items():
        bucket=buckets[addr(k)]
        if leaf(addr(k),bucket)!=record:raise ValueError('bucket digest mismatch')
        rows.update(bucket)
    return rows
