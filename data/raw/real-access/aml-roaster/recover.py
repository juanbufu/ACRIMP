"""Recover explicit actual coverage, committed cursor deltas and per-address query bounds."""
import ast,collections,datetime,json,pathlib,re,subprocess,sys
out=pathlib.Path(__file__).parent
repo=pathlib.Path(sys.argv[1])
head='8a59b903c21d24a896bb604c74ae618c52a5fec7'
def git(*args):
    return subprocess.check_output(['git','-C',repo,*args],text=True)
def blob(sha,path):
    return git('show',f'{sha}:{path}')
records=[]
files=[p for p in git('ls-tree','-r','--name-only',head,'reports').splitlines() if re.search('/report_.*[.]md$',p)]
for p in sorted(files):
    report=(repo/p).read_text()
    cov=re.search(r'(\d+) addresses attempted, (\d+) addresses fully scanned, (\d+) fetch failures',report)
    if not cov: continue
    attempted,full,fail=map(int,cov.groups())
    lower,upper=map(int,re.search(r'\*\*Coverage:\*\* blocks (\d+) to (\d+)',report).groups())
    sha=git('log','--diff-filter=A','-1','--format=%H',head,'--',p).strip()
    assert blob(sha,p)==report
    source=blob(sha,'roaster.py')
    tree=ast.parse(source)
    val=next(node.value for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='WATCHED_ADDRESSES' for t in node.targets))
    watch=list(ast.literal_eval(val))
    parent=sha+'^'
    prev=json.loads(blob(parent,'reports/scan_state.json'))
    after=json.loads(blob(sha,'reports/scan_state.json'))
    prior=prev['last_scanned_block']; new=after['last_scanned_block']
    start=prev.get('next_watch_index',0)%len(watch)
    targets=[watch[(start+i)%len(watch)] for i in range(attempted)]
    changed={a for a in new if new[a]!=prior.get(a)}
    assert changed.issubset(targets),(p,len(changed),len(targets))
    assert all(new[a]==upper for a in changed)
    if full==attempted and not fail: assert changed==set(targets)
    assert 'addr_start = max(addr_last + 1, default_start)' in source
    queries=[]
    for a in targets:
        lo=max(prior[a]+1,upper-199) if a in prior else max(1,upper-50000+1)
        queries.append({'address':a,'from_block':lo,'to_block':upper,'advanced':a in changed})
    observed_min=min((q['from_block'] for q in queries if q['advanced']),default=None)
    if observed_min is not None: assert lower==observed_min,(p,observed_min,lower)
    stamp=re.search(r'\*\*(20\d\d-\d\d-\d\d \d\d:\d\d) UTC\*\*',report).group(1).replace(' ','T')+'Z'
    records.append(dict(time=stamp,sha=sha,report=p,from_block=lower,to_block=upper,master_n=len(watch),addresses=targets,attempted=attempted,fully_scanned=full,failures=fail,queries=queries,source_commit=git('rev-parse',sha+':roaster.py').strip()))
records.sort(key=lambda r:r['time'])
(out/'executions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
selected=[r for r in records if r['fully_scanned']==r['attempted'] and not r['failures'] and len({q['from_block'] for q in r['queries']})==1][-12:]
assert all(a['to_block']<b['from_block'] for a,b in zip(selected,selected[1:])) and len(selected)==12
(out/'benchmark.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in selected))
print('reports',len(files),'coverage',len(records),'totals',[(r['attempted'],r['fully_scanned'],r['failures']) for r in records], 'chosen',selected[0]['time'],selected[-1]['time'])
