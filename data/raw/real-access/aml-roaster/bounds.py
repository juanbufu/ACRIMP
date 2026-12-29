"""Bound the omitted second head via documented real hits in 200-block scans."""
import pathlib,re,json,sys,subprocess
out=pathlib.Path(__file__).parent; repo=pathlib.Path(sys.argv[1])
rows=[json.loads(l) for l in (out/'history.jsonl').read_text().splitlines()]
old=sorted((r for r in rows if r['status']=='all_addresses_attempted' and r['q']==10 and r['report_bounds'][0]>0),key=lambda r:pathlib.Path(r['report']).name)
constraints=[]
for r in old:
    src=subprocess.check_output(['git','-C',repo,'cat-file','-p',r['code_blob']],text=True)
    # Restrict to fixed-window code before per-address backfill changed its semantics.
    if 'token_txs = get_token_transfers(address, start_block, latest)' not in src or 'start_block = latest - num_blocks + 1' not in src:continue
    report=(repo/r['report']).read_text()
    findings=re.findall(r'^\| \*\*Blocks\*\* \| (\d+(?:[-–—]\d+)?) \|$',report,re.M)
    if not findings and "**Block Range:** {finding['block_range']}" in src:
        findings=re.findall(r'^\*\*Block Range:\*\* (\d+(?:[-–—]\d+)?)$',report,re.M)
    if not findings:continue
    spans=[list(map(int,re.findall(r'\d+',f))) for f in findings]
    low=max(v[-1] for v in spans); high=min(v[0]+199 for v in spans)
    # AML's strategy 2 prints a single integer exclusively for the latest five blocks.
    if 'for offset in range(min(num_blocks, 5))' in src and '"block_range": str(block_num)' in src:
        for span in spans:
            if len(span)==1: high=min(high,span[0]+4)
    assert low<=high
    name=pathlib.Path(r['report']).name
    constraints.append({**r,'time':name[7:17]+'T'+name[18:20]+':'+name[20:22]+'Z','head_low':low,'head_high':high,'possibilities':1+high-low,'fetch_from':low-199,'fetch_to':high,'observed_finding_blocks':findings})
def write(name,r): (out/name).write_text(''.join(json.dumps(x)+'\n' for x in r))
write('head-constraints.jsonl',constraints)
narrow=[r for r in constraints if r['possibilities']<=5]
write('narrow-bounds.jsonl',narrow)
by_sha={r['sha']:r for r in constraints}
sample=[]
for i in range(8):
    a=old[(2*i+1)*len(old)//16].copy()
    name=pathlib.Path(a['report']).name
    a.update(from_block=a['report_bounds'][0],to_block=a['report_bounds'][1],time=name[7:17]+'T'+name[18:20]+':'+name[20:22]+'Z',bounds_status='reported nearby bounds; second block-head read unavailable',denominator=len(old))
    if a['sha'] in by_sha:a.update({k:by_sha[a['sha']][k] for k in ('head_low','head_high','possibilities','fetch_from','fetch_to')})
    sample.append(a)
write('old-reported-window-sensitivity.jsonl',sample)
print('constrained',len(constraints),'narrow',len(narrow),'exact',sum(r['possibilities']==1 for r in narrow),'sample',[(r['time'],r.get('possibilities'),r.get('fetch_from'),r.get('fetch_to')) for r in sample])
