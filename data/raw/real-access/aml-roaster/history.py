"""Classify evidence in all published scan reports at a fixed upstream revision."""
import ast,collections,functools,json,pathlib,re,subprocess,sys
from datetime import datetime
out=pathlib.Path(__file__).parent; repo=pathlib.Path(sys.argv[1])
head='8a59b903c21d24a896bb604c74ae618c52a5fec7'
def git(*args): return subprocess.check_output(['git','-C',repo,*args],text=True)
lines=git('log','--format=%H|%s','--no-renames','--diff-filter=A','--name-only',head,'--','reports/report_*.md').splitlines()
orig={}
for l in lines:
    if '|' in l:
        sha,sub=l.split('|',1)
    elif l.startswith('reports/report_') and 'Roaster report' in sub:
        orig[pathlib.Path(l).name]=sha
@functools.lru_cache(None)
def version(blob):
    src=git('cat-file','-p',blob)
    tree=ast.parse(src)
    val=next((node.value for node in tree.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='WATCHED_ADDRESSES' for t in node.targets)),None)
    watch=list(ast.literal_eval(val)) if val else []
    scan=next((ast.get_source_segment(src,n) for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='scan_recent_blocks'),'')
    return watch,scan
hist=[]
eligible=[]
for p in sorted((repo/'reports').rglob('report_*.md')):
    raw=p.read_text()
    sha=orig.get(p.name)
    rec=dict(report=str(p.relative_to(repo)),sha=sha)
    hist.append(rec)
    if not sha:rec['status']='missing_original_commit';continue
    blob=git('rev-parse',sha+':roaster.py').strip()
    watch,scan=version(blob)
    rec['code_blob']=blob
    rec['master_n']=len(watch)
    bounds=re.search(r'\*\*(?:Blocks|Blocks Scanned):\*\* (-?[\d,]+)\s*[–—-]\s*([\d,]+)',raw)
    if bounds: rec['report_bounds']=[int(x.replace(',','')) for x in bounds.groups()]
    finding='## Finding #' in raw
    if 'token_txs = get_token_transfers(address,' not in scan:
        rec['status']='no_target_erc20_branch';continue
    if 'for address, addr_info in WATCHED_ADDRESSES.items()' in scan:
        q=len(watch)
        rec['planned_q']=q
        has_early_abort='if not latest:' in scan
        explicit_failure=rec.get('report_bounds',[0,0])[1]==0
        if (has_early_abort and not finding) or explicit_failure:
            rec['status']='head_or_attempt_unverified';continue
        rec.update(status='all_addresses_attempted',addresses=watch,q=q)
        eligible.append(rec);continue
    cov=re.search(r'(\d+) addresses attempted, (\d+) addresses fully scanned, (\d+) fetch failure',raw)
    if 'batch_size' not in scan:rec['status']='unknown_scan_mode';continue
    try:
        prev=json.loads(git('show',sha+'^:reports/scan_state.json'))
    except subprocess.CalledProcessError:prev={'last_scanned_block':{}}
    after=json.loads(git('show',sha+':reports/scan_state.json'))
    idx=prev.get('next_watch_index',0)%len(watch)
    changed={a for a,v in after['last_scanned_block'].items() if prev['last_scanned_block'].get(a)!=v}
    q=int(cov[1]) if cov else len(changed)
    targets=[watch[(idx+i)%len(watch)] for i in range(q)]
    if not changed.issubset(targets):
        rec['status']='ambiguous_cursor_targets';continue
    if not cov and not changed:
        rec['status']='attempt_unverified';continue
    rec.update(status='reported_attempts' if cov else 'advanced_cursor',addresses=targets,q=q)
    if cov:rec.update(fully_scanned=int(cov[2]),failures=int(cov[3]))
    heads={after['last_scanned_block'][a] for a in changed}
    if len(heads)==1:
        h=heads.pop()
        rec['queries']=[{'address':a,'from_block':max(h-199,prev['last_scanned_block'][a]+1) if a in prev['last_scanned_block'] else max(1,h-49999),'to_block':h} for a in targets]
    eligible.append(rec)
(out/'history.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in hist))
print('total',len(hist),'status',collections.Counter(r['status'] for r in hist),'eligible',len(eligible),'q',collections.Counter(r['q'] for r in eligible),'source_hashes',len(set(r.get('code_blob') for r in hist)))
