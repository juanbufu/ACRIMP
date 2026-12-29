"""Enumerate applicants via canonical event logs and confirm complete contiguous contract indices."""
from acquire import ADD, END, OUT, POH, START, archive, keccak, multicall, read, save, selector
EVID='0x'+keccak(b'Evidence(address,uint256,address,string)').hex()
def at_height(events,block):
    found={}
    for topic,addr,n in events:
        if n<=block: found[addr]=min(n,found.get(addr,n))
    regular={r[1] for r in events if r[0]==ADD and r[2]<=block}
    keys=sorted(found)
    confirmed={}
    for k in range(0,len(keys),180):
        batch=keys[k:k+180]
        for a,entry in multicall(batch,block).items():
            # Submission zero exists only once. Exclude the default zero struct for unknown addresses.
            if entry[:3]!=[0,False,0] or a in regular:
                confirmed[a]=entry
    expected=int.from_bytes(archive(POH,selector('submissionCounter()'),block),'big')
    assert len(confirmed)==expected and {e[2] for e in confirmed.values()}==set(range(expected)),(len(confirmed),expected)
    return {a:found[a] for a in confirmed},confirmed

if __name__=='__main__':
    events=read("candidate-events.json.gz")
    keys,states=at_height(events,START-1)
    print('initial enumerated',len(keys),flush=True)
    dur=int.from_bytes(archive(POH,selector('submissionDuration()'),START-1),'big')
    save('initial-registry.json.gz',dict(block=START-1,count=len(keys),duration=dur,entries=states))
    # New registrants have canonical submission events. Candidate evidence IDs may be offset by request index.
    # Validate only the additional candidates and require complete index range at each end.
    for upper,name in [(END-1,'addresses.json.gz'),(13_599_999,'addresses-combined.json.gz')]:
        possible={}
        for topic,a,n in events:
            if a not in keys and n<=upper: possible[a]=min(n,possible.get(a,n))
        new={}
        indices=set()
        for off in range(0,len(possible),180):
            for a,e in multicall(sorted(possible)[off:off+180],upper).items():
                if e[2]>=len(keys):
                    new[a]=possible[a]
                    indices.add(e[2])
        n=int.from_bytes(archive(POH,selector('submissionCounter()'),upper),'big')
        assert len(new)==n-len(keys) and indices==set(range(len(keys),n)),(upper,len(new),n)
        save(name,{**keys,**new})
        print('enumerated through',upper,n,flush=True)
