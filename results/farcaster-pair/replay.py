"""Run from repo root: PYTHONPATH=. .venv/bin/python results/farcaster-pair/replay.py"""
import csv
import gzip
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from screening.daily_binding import replay as r
from screening.binding_workloads import adaptive_directory as directory, adaptive_fused as fused
from screening.binding_workloads import fresh72_replay as fresh, fresh_miller, hybrid_farcaster4k as common
from screening.binding_workloads import miller_six as six, page4k_index as ix, pickle_port

OUT = Path(__file__).resolve().parent
ARMS = ("compact-deep", "compact-leaf", "pickle-demand", fresh_miller.MILLER)
TARGET = (3630,3636)


def witness(levels, selected, n):
    selected = set(selected)
    for level, layer in enumerate(levels[:-1]):
        for pos in sorted(selected):
            sibling = pos ^ 1
            if sibling not in selected and (sibling << level) < n:
                yield level,sibling,layer[sibling]
        selected = {p >> 1 for p in selected}


def point_data(raw, wire, row, state):
    keys = list(row.q)
    assert len(keys)==1
    k, prefix = keys[0],keys[0][0]
    pid = ix.page_id(k)
    page = state.pages[pid]
    header_size = int.from_bytes(wire[:4],"big")
    count = int.from_bytes(wire[4+header_size:6+header_size],"big")
    flags = wire[6+header_size:6+header_size+(count+7)//8]
    assert raw[:header_size] == wire[4:4+header_size]
    top = r.Reader(raw)
    headers = r.Reader(top.frame())
    leafhead = r.Reader(headers.frame())
    n = int.from_bytes(leafhead.take(4),"big")
    opens = int.from_bytes(leafhead.take(4),"big")
    revealed = []
    for _ in range(opens):
        pos = int.from_bytes(leafhead.take(4),"big")
        address = leafhead.take(20)
        value = int.from_bytes(leafhead.take(leafhead.take(1)[0]),"big")
        assert (page.keys[pos],page.mapping[address]) == (address,value)
        revealed.append(dict(index=pos,key=address.hex(),value=value))
    leafhead.done()
    within_n = int.from_bytes(headers.take(2),"big")
    headers.done()
    layout = [(f"page{pid}/height{lev}/position{idx}",value) for lev,idx,value in
              witness(page.levels,[v["index"] for v in revealed],n)]
    assert len(layout)==within_n
    layers = [layer[(prefix*16)>>d:((prefix+1)*16)>>d] for d,layer in enumerate(state.levels[:5])]
    for lev,pos,value in witness(layers,[pid & 15],16):
        layout.append((f"shard{prefix}/page-tree-height{lev}/position{pos}",value))
    payload=r.Reader(wire[6+header_size+len(flags):])
    nodes=[]
    for j,(name,value) in enumerate(layout):
        assert top.take(32)==value
        ref = bool(flags[j//8] & (1<<(j%8)))
        v = payload.take(2 if ref else 32)
        assert (int.from_bytes(v,"big")==int.from_bytes(value[:2],"big") & 4095) if ref else (v==value)
        nodes.append(dict(node=name,form="slot-reference" if ref else "literal",B=len(v),digest=value.hex()))
    top.done();payload.done()
    return dict(encoded_B=len(wire),header_B=header_size,encoder_count_header_B=6,
                flags_B=len(flags),page_id=pid,page_population=n,revealed= revealed,nodes=nodes,
                encoded_hex=wire.hex())


def inspect_top(sender, arm, state, row, prior, prior_cache, packet):
    scopes=sender.scopes
    assert len(scopes)==1
    frontier=directory.frontier(scopes)
    actual=lambda n: directory.current(state,n)
    valid=[n for n in frontier if prior[n]==actual(n)]
    missing=[n for n in frontier if n not in valid]
    free=[256+scopes[0]]
    extras={}
    if arm==fresh_miller.MILLER:
        carried=sender.carried
        head=len(packet)-32*len(carried)
        stream=packet[head:]
        assert stream==b"".join(actual(n) for n in carried)
        kind=packet[:1]
        explicit=packet[1] if kind in (b"B",b"X") else 0
        sides=packet[2] if kind==b"X" else packet[1] if kind==b"L" else 0
        known=state.root
        events=[]
        for i,(node,child) in enumerate(sender.walk()):
            sibling=child^1
            if known in prior_cache:
                events.append(dict(parent=node,child=child,sibling=sibling,kind="cached-projection"))
                known=actual(child)
            else:
                side=bool(sides & (1<<i))
                child_tag=bool(explicit & (1<<i))
                events.append(dict(parent=node,child=child,sibling=sibling,kind="side-position" if side else "send-sibling",
                                   send_child_to_open_cached_projection=child_tag))
                known=actual(child) if child_tag else None
        extras=dict(walk=events)
    else:
        carried=six.parse_corrections(packet,scopes)
        head=len(packet)-len(carried)*32
        if packet[:1]==b"M":
            payload=packet[1+(len(frontier)+7)//8:]
            assert payload==b"".join(actual(n) for n in carried)
        else:
            width=2 if packet[:1]==b"C" else 1
            payload=packet[1:]
            assert payload==b"".join((n if width==2 else n-256).to_bytes(width,"big")+
                                     actual(n) for n in carried)
        if arm in ("compact-deep","compact-leaf"):
            repairs=[]
            for n in missing:
                cur=n
                while cur<256:
                    a,b=cur*2,cur*2+1
                    va,vb=(prior[a]==actual(a),prior[b]==actual(b))
                    if va==vb: break
                    cur=b if va else a
                target=n if arm=="compact-leaf" and cur<256 else cur
                descend=target
                side=[]
                while descend!=n:
                    assert prior[descend^1]==actual(descend^1)
                    side.append(descend^1);descend//=2
                repairs.append(dict(frontier=n,send=target,reused_siblings_for_repair=side))
            extras=dict(repairs=repairs)
    inspect=set(frontier) | set(carried) | {5,10,11,22,23}
    before={n:("absent" if prior[n] is None else "current" if prior[n]==actual(n) else "stale")
            for n in sorted(inspect)}
    return dict(form=packet[:1].decode(),encoded_B=len(packet),non_digest_B=head,pre_directory_status=before,
                frontier=frontier,point_supplied_leaf=free,matching_frontier=valid,
                other_matching_frontier=[n for n in valid if n not in free],missing_frontier=missing,
                sent_nodes=carried,sent_digests=[actual(n).hex() for n in carried],
                encoded_hex=packet.hex(),**extras)


def observe(arm,pair,row,who,state,pub):
    client,sender=pair
    pos=row.version()
    wire=[]
    decode=r.Reader
    class Record(decode):
        def __init__(self,b):
            if b[:len(pos)]==pos:
                wire.append(b)
            super().__init__(b)
    standard=sender.encode
    evidence={}
    if arm==fresh_miller.MILLER: sender.capture=True
    def intercept(raw, point=False, dry=False):
        if not point:
            prior = sender.tree.copy()
            projections = dict(sender.cache) if arm==fresh_miller.MILLER else {}
        packet = standard(raw,point,dry)
        if point:
            evidence['point']=point_data(raw,packet,row,state)
        else:
            evidence['directory']=inspect_top(sender,arm,state,row,prior,projections,packet)
        return packet
    sender.encode=intercept
    try:
        with patch.object(r,"Reader",Record):
            rec,_=common.exchange(arm,pair,who,row,state,None,pub)
    finally:
        del sender.encode
        if arm==fresh_miller.MILLER: sender.capture=False
    req,response=wire
    assert (len(req),len(response))==(rec["request_B"],rec["reply_B"])
    pt,dr=evidence.get("point",{}),evidence["directory"]
    fixed_reply=12+32+32+1
    point_frame = 4+pt['encoded_B'] if pt else 0
    assert len(response)==fixed_reply+1+point_frame+4+dr['encoded_B']
    return dict(arm=arm,request_B=len(req),reply_B=len(response),total_B=len(req)+len(response),
        request_hex=req.hex(),reply_hex=response.hex(),
        request_fields=dict(position_B=12,flags_B=1,key_count_B=2,key_block_B=len(req)-16,point_mode_B=1),
        reply_fields=dict(position_B=12,root_B=32,MAC_B=32,skip_B=1,missing_bitmap_B=1,
                         point_frame_B=4 if pt else 0,point_B=pt.get("encoded_B",0),
                         directory_frame_B=4,directory_B=dr["encoded_B"]),**evidence)



def run():
    initial,events=fresh.load_trace(fresh.INPUT)
    manifest=json.loads(fresh.INPUT.with_name("inputs.json").read_text())
    assert sha256(fresh.INPUT.read_bytes()).hexdigest()==manifest["input_sha256"]
    state=ix.Index(initial)
    peak=Counter()
    sessions={}
    pub=pickle_port.Publisher()
    seq=writes=0
    records=[]
    intervals=[]
    with ix.codec(),patch.object(fused,"consume",six.consume_checkpoint):
        for row,who,edits in events:
            if edits:
                state.update(edits)
                for k,v in edits:
                    if v: initial[k]=v
                    else: initial.pop(k,None)
                pub.update(state,edits)
                writes+=1
                if TARGET[0]<=seq<TARGET[1]:
                    intervals.append(dict(after_ordinal1=seq,writes=[(k.hex(),v) for k,v in edits]))
                continue
            seq+=1
            if who not in sessions:
                sessions[who]={a:(fresh_miller.setup(a) if a==fresh_miller.MILLER else common.setup(a,pub)) for a in ARMS}
            assert tuple(initial.get(k,0) for k in row.q)==row.truth
            for arm,pair in sessions[who].items():
                if seq in TARGET:
                    detail=observe(arm,pair,row,who,state,pub)
                    records.append(dict(ordinal1=seq,seq0=seq-1,position=row.version().hex(),block=row.b,
                        tx_index=row.txi,call_index=row.i,caller=who.hex(),query=[k.hex() for k in row.q],
                        answer=list(row.truth),root=state.root.hex(),**detail))
                else:
                    common.exchange(arm,pair,who,row,state,None,pub)
                size=fresh_miller.persistent(pair[0])
                peak[arm]=max(peak[arm],size)
                assert size<=r.LIMIT
            if seq==TARGET[1]:break
    with gzip.open(fresh.OUT/"controls-0-queries.csv.gz","rt") as f:
        expected={(int(v["seq"]),v["arm"]):v for v in csv.DictReader(f) if int(v["seq"])+1 in TARGET}
    for v in records:
        if v["arm"]!="pickle-demand":
            ref=expected[v["seq0"],v["arm"]]
            assert (v["request_B"],v["reply_B"],v["position"])==(int(ref["request_B"]),int(ref["reply_B"]),ref["position"])
    report=dict(window=[manifest['start_utc'],manifest['end_exclusive_utc']],source_sha256=manifest["input_sha256"],
                prefix_queries=seq,prefix_write_groups=writes,prefix_sessions=len(sessions),
                cache_limit_B=r.LIMIT,peak_observed_B=peak,intervening_writes=intervals,reads=records)
    (OUT/"wire.json").write_text(json.dumps(report,indent=2)+"\n")
    with (OUT/"wire.csv").open("w") as f:
        w=csv.writer(f)
        w.writerow(("ordinal1","arm","request_B","reply_B","point_B","directory_B","directory_nodes_on_wire","total_B"))
        for v in records:
            w.writerow((v["ordinal1"],v["arm"],v["request_B"],v["reply_B"],v["reply_fields"]["point_B"],
                        v["directory"]["encoded_B"]," ".join(map(str,v["directory"]["sent_nodes"])),v["total_B"]))
    print((OUT/"wire.csv").read_text())


if __name__=="__main__":
    run()
