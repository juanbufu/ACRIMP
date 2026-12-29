"""Build checked full-registry replay inputs from SQD reads and committed storage diffs."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import struct
from acquire import END, GET, OUT, POH, START, UBI, archive, multicall, read, selector
from eth_hash.auto import keccak
import gzip
import json

MASK64=(1<<64)-1
def unpack(word):
    val=int(word or '0x0',16)
    registered=(val>>8)&255
    assert registered in (0,1)
    return (val>>24)&MASK64,bool(registered)
def active(entry,clock,duration):
    ts,reg=entry
    return int(reg and clock-ts<=duration)
def iso(ts):
    return datetime.fromtimestamp(ts,tz=timezone.utc).isoformat()
def document_window(blocks,candidates,states,duration,lo,hi,suffix=''):
    clock=blocks[0]['header']['timestamp']
    last=blocks[-1]['header']['timestamp']
    assert blocks[0]['header']['number']==lo and blocks[-1]['header']['number']==hi-1
    assert not any(reg and ts+duration<=last for ts,reg in states.values()),'expiration needs exact block tick'
    members={a for a,v in states.items() if active(v,clock,duration)}
    initial=len(members)
    lines=[f'I\t{a}\t1\n' for a in sorted(members)]
    storage={'0x'+keccak(bytes.fromhex(a).rjust(32,b'\0')+(9).to_bytes(32,'big')).hex():a for a in candidates}
    counts=Counter()
    classifications=Counter()
    prev=None
    touched=set()
    queried=set()
    outputs=sha256()
    for block in blocks:
        bn=block['header']['number']
        clock=block['header']['timestamp']
        by_tx=defaultdict(lambda: [[],[]])
        for c in block['calls']:
            if c[2][:10]!=GET:
                assert not c[3],'unexpected duration change'
                continue
            by_tx[c[0]][0].append(c)
        for diff in block['diffs']:
            assert not diff['key'].startswith('0x') or int(diff['key'],16)!=3,'review duration storage update'
            if diff['key'] in storage:
                by_tx[diff['transactionIndex']][1].append(diff)
        for tx,(calls,diffs) in sorted(by_tx.items()):
            reads=sorted(calls,key=lambda c:c[1])
            updates=[]
            for diff in diffs:
                a=storage[diff['key']]
                counts['checked_submission_slot_diffs']+=1
                old=unpack(diff.get('prev'))
                new=unpack(diff.get('next'))
                assert old==states.get(a,(0,False)),(bn,tx,a,old,states.get(a))
                if new[1]: assert new[0]+duration>last
                touched.add(a)
                if active(old,clock,duration)!=active(new,clock,duration):
                    updates.append((a,active(new,clock,duration)))
                states[a]=new
            accepted=[c for c in reads if c[3]]
            if updates and accepted:
                # UBI can start accrual inside the transaction that approved the same member.
                # A unique flipping bit and a read returning the new bit establish W-before-Q.
                assert len(updates)==1 and all(
                    c[2][-40:]==updates[0][0] and int(c[4],16)==updates[0][1] for c in accepted
                ),('ambiguous intra-transaction order',bn,tx)
                counts['write_then_read_same_transaction']+=1
            if updates:
                lines.append('W\t'+','.join(f'{a}={v}' for a,v in sorted(updates))+'\n')
                counts['write_groups']+=1
                counts['key_writes']+=len(updates)
            for i,(_,path,inp,committed,output) in enumerate(reads):
                counts['all_ubi_registry_reads']+=1
                if not committed:
                    counts['uncommitted_calls']+=1
                    outcome='missing' if not output or output=='0x' else ('true' if int(output,16) else 'false')
                    counts['uncommitted_output_'+outcome]+=1
                    continue
                a=inp[-40:]
                truth=int(output,16)
                assert truth==active(states.get(a,(0,False)),clock,duration),(bn,tx,path,a,truth)
                queried.add(a)
                kind='first' if prev is None else ('repeat' if a==prev else 'switch')
                prev=a
                classifications[kind]+=1
                counts['present_reads']+=truth
                pos=struct.pack('>III',bn,tx,i).hex()
                lines.append(f'Q\t{pos}\t{UBI}\t{kind}\t{a}={truth}\n')
                outputs.update(f'{pos} {a} {truth}\n'.encode())
    assert counts['checked_submission_slot_diffs']>0
    final_to_check=sorted(touched|queried)
    for start in range(0,len(final_to_check),180):
        fetched=multicall(final_to_check[start:start+180],hi-1)
        for a,(ts,reg,index) in fetched.items():
            assert (ts,reg)==states.get(a,(0,False)),(a,ts,reg,states.get(a))
    assert int.from_bytes(archive(POH,selector('submissionCounter()'),hi-1),'big')==sum(h<hi for h in candidates.values())
    assert int.from_bytes(archive(POH,selector('submissionDuration()'),hi-1),'big')==duration
    out='inputs'+suffix
    raw=''.join(lines).encode()
    (OUT/(out+'.tsv.gz')).write_bytes(gzip.compress(raw,mtime=0))
    meta=dict(block_start=lo,block_end_exclusive=hi,start_utc=iso(blocks[0]['header']['timestamp']),last_included_utc=iso(last),
              initial_members=initial,final_members=sum(active(e,last,duration) for e in states.values()),full_registry=True,
              all_known_submissions_end=sum(h<hi for h in candidates.values()),natural_expiries=0,
              archive_final_checked_addresses=len(final_to_check),distinct_query_targets=len(queried),
              queries=sum(classifications.values()),parts=dict(classifications),counts=dict(counts),
              first_block_hash=blocks[0]['header']['hash'],last_block_hash=blocks[-1]['header']['hash'],
              read_answers_sha256=outputs.hexdigest(),uncompressed_input_sha256=sha256(raw).hexdigest())
    (OUT/(out+'.json')).write_text(json.dumps(meta,indent=2)+'\n')
    print(meta,flush=True)

def main():
    registry=read('initial-registry.json.gz')
    states={a:(ts,reg) for a,(ts,reg,index) in registry['entries'].items()}
    candidates=read('addresses.json.gz')
    document_window(read('window.json.gz'),candidates,states,registry['duration'],START,END)
    if (OUT/'window-ext.json.gz').exists() and (OUT/'addresses-combined.json.gz').exists():
        candidates=read('addresses-combined.json.gz')
        document_window(read('window-ext.json.gz'),candidates,states,registry['duration'],END,13_600_000,'-ext')
if __name__=='__main__':main()
