"""Persistent CPython object graph; identities for deduplication, never hash content."""
import csv, json, math, pathlib, statistics, sys
from collections import Counter
from screening.binding_workloads.page4k_index import page_id

OUT=pathlib.Path(__file__).resolve().parent

def objects(*roots, skip=(), shallow=()):
    sizes={}
    stop={id(x) for x in shallow}
    def visit(x):
        key=id(x)
        if key in sizes or key in skip or sys._is_immortal(x): return
        if isinstance(x,str) and sys._is_interned(x): return
        sizes[key]=sys.getsizeof(x)
        if key in stop: return
        if isinstance(x,(list,tuple)):
            for child in x: visit(child)
        elif isinstance(x,dict):
            for k,v in x.items(): visit(k); visit(v)
        elif hasattr(x,'__dict__'):
            visit(vars(x))
        elif not isinstance(x,(bytes,str,int,bytearray)):
            raise ValueError(type(x))
    for x in roots: visit(x)
    return sizes

class Shared:
    def __init__(self):
        self.refs=Counter(); self.total=0
    def add(self, sizes):
        for k,b in sizes.items():
            if not self.refs[k]: self.total+=b
            self.refs[k]+=1
    def remove(self, sizes):
        for k,b in sizes.items():
            self.refs[k]-=1
            if self.refs[k]==0: del self.refs[k]; self.total-=b
            elif self.refs[k]<0: raise AssertionError(k)

class Census:
    def __init__(self,state,book,view,sessions):
        self.state,self.book,self.view,self.sessions=state,book,view,sessions
        self.base=Shared()
        self.fixed=[state.pages,state.images,state.levels,state.top,*state.levels]
        self.base.add(objects(*self.fixed,shallow=self.fixed))
        for i in range(len(state.pages)): self.base.add(self.page(i))
        for layer in state.levels:
            for digest in layer: self.base.add(objects(digest))
        self.base.add(self.meta())
        self.by_caller={}; self.peaks={}; self.last={}; self.days=[]; self.records=[]
        self.daily={}; self.day=0
        self.measure(0,'build')
    def page(self,i):
        return objects(self.state.pages[i],self.state.images[i])
    def meta(self):
        # Shared index and publisher state, but not back-pointers to a live session.
        omit={id(x) for x in self.fixed}
        if self.state.sender is not None: omit.add(id(self.state.sender))
        return objects(self.state,self.view,self.book,skip=omit)
    def affected(self,edits):
        dirty={page_id(k) for k,v in edits}
        for i in dirty: yield self.page(i)
        for layer in self.state.levels:
            for i in dirty: yield objects(layer[i])
            dirty={i//2 for i in dirty}
        yield self.meta()
    def before_update(self,edits):
        for part in self.affected(edits): self.base.remove(part)
    def after_update(self,edits,seq):
        for part in self.affected(edits): self.base.add(part)
        self.measure(seq,'update')
    def read(self,caller,seq,day):
        self.day=day
        session=self.sessions[caller]
        client,sender=session.deep
        assert sender.state is self.state and session.table is None
        # Caller address and deep tuple included. Only the verifier object and its children are excluded.
        self.by_caller[caller]=objects(caller,session,skip={id(client),id(self.state)})
        self.measure(seq,'query')
    def measure(self,seq,kind):
        combined={}
        for k,sizes in self.by_caller.items():
            # per-session footprint if it alone held these objects; shared index objects excluded.
            size=sum(b for key,b in sizes.items() if key not in self.base.refs)
            self.peaks[k]=max(self.peaks.get(k,0),size)
            self.last[k]=size
            combined.update(sizes)
        mirrors=sys.getsizeof(self.sessions)+sum(b for k,b in combined.items() if k not in self.base.refs)
        total=self.base.total+mirrors
        for field,val in [('combined',total),('mirrors',mirrors),('shared',self.base.total),('active',len(self.sessions))]:
            if field not in self.daily or val>self.daily[field]:
                self.daily[field]=val
                if field in ('combined','mirrors'):
                    self.daily[field+'_seq']=seq; self.daily[field+'_at']=kind
                    self.daily[field+'_active']=len(self.sessions)
                    self.daily[field+'_mirror_B']=mirrors
                    self.daily[field+'_shared_B']=self.base.total
    def end_day(self,day):
        # Fresh complete graph traversal checks the incremental index ledger at start/end of month only.
        if day in (0,29):
            skip={id(self.state.sender)} if self.state.sender is not None else set()
            full=sum(objects(self.state,self.book,self.view,skip=skip).values())
            assert full==self.base.total,(day,full,self.base.total)
        self.days.append(dict(day=day,**self.daily))
        self.records.extend(dict(day=day,caller=k.hex(),peak_B=p,end_B=self.last[k]) for k,p in self.peaks.items())
        self.daily={}; self.by_caller.clear(); self.peaks.clear(); self.last.clear()
    def finish(self,arm,day):
        self.end_day(day)
        for name,rows in [('sessions',self.records),('days',self.days)]:
            with (OUT/f'{arm}-{name}.csv').open('w') as f:
                w=csv.DictWriter(f,rows[0]); w.writeheader();w.writerows(rows)
        assert len(self.days)==30 and len(self.records)==160
        values=sorted(r['peak_B'] for r in self.records)
        row={'caller_days':len(values),'p50_session_peak_B':statistics.median(values),'p95_session_peak_B':values[math.ceil(.95*len(values))-1],'max_session_peak_B':max(values)}
        for field in ('combined','shared','mirrors','active'):
            best=max(self.days,key=lambda d:d[field])
            row[field+'_peak']=best[field]
            if field in ('combined','mirrors'): row[field+'_peak_details']=best
        (OUT/f'{arm}-retained.json').write_text(json.dumps(row,indent=2)+'\n')
        print(arm,row['mirrors_peak'],row['combined_peak'],flush=True)
