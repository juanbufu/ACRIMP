"""Read measured run artifacts; never invent or extrapolate network timings."""
import argparse,csv,hashlib,html,json,statistics
from collections import defaultdict
from pathlib import Path

LABELS={'compact':'Compact proof','canopy':'Fixed canopy','lru':'LRU','greedy':'Greedy','two_swap':'Two-swap','joint':'Joint search','working_set':'Working-set','full_leaves':'All leaves','full_tree':'Full tree'}
CN={'compact':'无缓存紧凑证明','canopy':'固定上层缓存','lru':'LRU共享缓存','greedy':'强贪心','two_swap':'两项交换','joint':'联合搜索','working_set':'按需全保留','full_leaves':'全叶摘要缓存','full_tree':'全树缓存'}
ORDER=list(LABELS)

def flatten(d):
 t=d['totals'];logs=d['batch_logs'];upd=d['update_logs'];init=d['initialization']
 return {'trace':d['trace'],'seed':d['seed'],'method':d['method'],'capacity':d['capacity'],'pool_size':d['pool_size'],'compression':d['compression'],'records':d['record_count'],'batches':d['batches'],'wire_bytes':t['wire_bytes'],'init_wire_bytes':init['wire_bytes'],'query_wire_bytes':sum(x['wire_bytes'] for x in logs),'update_wire_bytes':sum(x['wire_bytes'] for x in upd),'proof_bytes':sum(x['proof_bytes'] for x in logs),'task_wall_ms':d['elapsed_ns']/1e6,'load_tree_ms':d['load_tree_ns']/1e6,'cold_wall_ms':(d['load_tree_ns']+d['elapsed_ns'])/1e6,'process_cpu_ms':d['process_cpu_ns']/1e6,'planning_ms':t.get('planning_ns',0)/1e6,'admission_ms':t.get('cache_admission_ns',0)/1e6,'metadata_ms':t.get('metadata_maintenance_ns',0)/1e6,'update_wall_ms':sum(x['wall_ns'] for x in upd)/1e6,'query_verify_ms':t.get('verification_decode_ns',0)/1e6,'init_verify_ms':init.get('verification_ns',0)/1e6,'cache_bytes':d['max_cache_resident_deep_bytes'],'metadata_bytes':d['max_metadata_deep_bytes'],'peak_process_rss_bytes':d['peak_process_rss_bytes'],'p50_batch_ms':statistics.median(x['wall_ns'] for x in logs)/1e6,'p95_batch_ms':sorted(x['wall_ns'] for x in logs)[min(len(logs)-1,int(.95*len(logs)))]/1e6,'policy_evaluations':sum(x.get('policy',{}).get('evaluated_sets',0) for x in logs)}

def table(headers,rows):
 md='| '+' | '.join(headers)+' |\n| '+' | '.join('---' for _ in headers)+' |\n'
 md+=''.join('| '+' | '.join(str(v) for v in row)+' |\n' for row in rows)
 ht='<div class="scroll"><table><thead><tr>'+''.join('<th>'+html.escape(str(h))+'</th>' for h in headers)+'</tr></thead><tbody>'
 ht+=''.join('<tr>'+''.join('<td>'+html.escape(str(v))+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table></div>'
 return md,ht

def main():
 p=argparse.ArgumentParser();p.add_argument('--run',default='round1-v2');a=p.parse_args()
 root=Path(__file__).resolve().parents[1];src=root/'results/raw'/a.run;out=root/'results';out.mkdir(exist_ok=True)
 manifest=json.loads((src/'manifest.json').read_text());assert manifest['status']=='complete',manifest['status']
 for name,digest in manifest['sources'].items():
  assert hashlib.sha256((root/name).read_bytes()).hexdigest()==digest,('runtime source drift',name)
 ds=[]
 for j in manifest['jobs']:
  stem=f"{Path(j['trace']).stem}-{j['method']}-c{j['capacity']}-{j['compression']}-p{j['pool_size']}"
  d=json.loads((src/f'{stem}.json').read_text());d['_file']=str((src/f'{stem}.json').relative_to(out));ds.append(d)
  trace=json.loads((root/j['trace']).read_text());assert len(d['batch_logs'])==len(trace['batches'])
  assert d['data_sha256']==trace['input_sha256'];assert d['record_count']==145329
  assert d['final_version']==len(trace['updates'])
  assert d['totals']['wire_bytes']==d['initialization']['wire_bytes']+sum(x['wire_bytes'] for x in d['batch_logs'])+sum(x['wire_bytes'] for x in d['update_logs'])
  for row in d['batch_logs']:
   assert row['wire_bytes']==row['request_wire_bytes']+row['response_wire_bytes']
   if not d['full_baseline_unconstrained']:assert row['cache_entries']<=d['capacity']
 groups=defaultdict(list)
 for d in ds:groups[d['trace'],d['seed']].append(d)
 for rows in groups.values():
  assert len({d['final_root'] for d in rows})==1
  assert len({d['initial_root'] for d in rows})==1
 rows=[flatten(d) for d in ds]
 with (out/'summary.csv').open('w') as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
 keyed={(r['trace'],r['seed'],r['capacity'],r['pool_size'],r['compression'],r['method']):r for r in rows}
 comparisons=[]
 for r in rows:
  if r['method']!='joint':continue
  for method in ['greedy','two_swap']:
   b=keyed[(*[r[k] for k in ['trace','seed','capacity','pool_size','compression']],method)]
   comparisons.append({'trace':r['trace'],'seed':r['seed'],'capacity':r['capacity'],'pool_size':r['pool_size'],'compression':r['compression'],'baseline':method,'joint_wire_bytes':r['wire_bytes'],'baseline_wire_bytes':b['wire_bytes'],'wire_saved_bytes':b['wire_bytes']-r['wire_bytes'],'wire_saved_percent':100*(b['wire_bytes']-r['wire_bytes'])/b['wire_bytes'],'joint_wall_ms':r['task_wall_ms'],'baseline_wall_ms':b['task_wall_ms'],'joint_wall_ratio':r['task_wall_ms']/b['task_wall_ms']})
 with (out/'paired-comparisons.csv').open('w') as f:
  w=csv.DictWriter(f,fieldnames=list(comparisons[0]));w.writeheader();w.writerows(comparisons)
 metrics={'runs':len(rows),'pair_count':len(comparisons),'vs_greedy':{},'vs_two_swap':{}}
 for b in ['greedy','two_swap']:
  rs=[x for x in comparisons if x['baseline']==b]
  metrics['vs_'+b]={'pairs':len(rs),'less_wire':sum(x['wire_saved_bytes']>0 for x in rs),'same_wire':sum(x['wire_saved_bytes']==0 for x in rs),'more_wire':sum(x['wire_saved_bytes']<0 for x in rs),'median_wall_ratio':statistics.median(x['joint_wall_ratio'] for x in rs),'max_wire_saved_percent':max(x['wire_saved_percent'] for x in rs),'min_wire_saved_percent':min(x['wire_saved_percent'] for x in rs)}
 (out/'audit.json').write_text(json.dumps({'metrics':metrics,'checks':['all completed jobs exist','all145329rows','input SHA256 matched','full horizon','identical final roots per trace','wire components sum','bounded cache capacity','runtime source hashes matched'],'code_hash':manifest['code_hash']},indent=2)+'\n')
 import matplotlib
 matplotlib.use('Agg')
 import matplotlib.pyplot as plt
 fig,axes=plt.subplots(4,2,figsize=(12,15),layout='constrained')
 colors=['#c4d900' if m=='joint' else '#343d46' if m in ['greedy','two_swap'] else '#a4afb6' for m in ORDER]
 for i,tr in enumerate(['uniform','bundles','drift','updates']):
  subset=[r for r in rows if r['trace']==tr and r['compression']=='none' and r['pool_size']==10 and r['capacity'] in [0,64]]
  for col,key,div,title in [(0,'wire_bytes',1024,'Total wire (KiB; initialization included)'),(1,'task_wall_ms',1,'Task wall (ms; planning included)')]:
   vals=[statistics.median(r[key] for r in subset if r['method']==m)/div for m in ORDER]
   ax=axes[i,col];ax.barh([LABELS[m] for m in ORDER],vals,color=colors);ax.invert_yaxis();ax.set_xscale('log');ax.set_title(tr+' | '+title);ax.grid(axis='x',alpha=.2)
 fig.suptitle('Hop 145,329 records | 96 x 16 queries | bounded caches: 64 entries\nMedian of two synthetic trace seeds; local socketpair, not production traffic',fontsize=12)
 fig.savefig(out/'comparison.png',dpi=150);plt.close(fig)
 # Measured cumulative amortization, never extrapolated beyond observed requests.
 fig,axes=plt.subplots(1,2,figsize=(12,4.8),layout='constrained')
 for ax,tr in zip(axes,['bundles_long','uniform_long']):
  for m in ['compact','greedy','joint','working_set','full_leaves','full_tree']:
   d=next(d for d in ds if d['trace']==tr and d['method']==m)
   total=d['initialization']['wire_bytes'];ys=[]
   for b in d['batch_logs']:total+=b['wire_bytes'];ys.append(total/1024/1024)
   ax.plot(range(1,len(ys)+1),ys,label=LABELS[m],linewidth=1.5)
  ax.set_title(tr);ax.set_xlabel('Completed batches (16 records each)');ax.set_ylabel('Cumulative actual wire (MiB)');ax.grid(alpha=.2)
 axes[1].legend(fontsize=8);fig.savefig(out/'amortization.png',dpi=150);plt.close(fig)
 fig,axes=plt.subplots(1,2,figsize=(12,4.8),layout='constrained')
 for ax,key,label in zip(axes,['cache_bytes','peak_process_rss_bytes'],['Resident cache (KiB, object estimate)','Peak whole-process RSS (MiB, measured)']):
  sub=[r for r in rows if r['trace']=='bundles' and r['seed']==17 and r['compression']=='none' and r['pool_size']==10 and r['capacity'] in [0,64]]
  vals=[next(r[key] for r in sub if r['method']==m)/(1024 if key=='cache_bytes' else 1024**2) for m in ORDER]
  ax.barh([LABELS[m] for m in ORDER],vals,color=colors);ax.invert_yaxis();ax.set_xscale('log');ax.set_title(label);ax.grid(axis='x',alpha=.2)
 fig.savefig(out/'memory.png',dpi=150);plt.close(fig)
 # Machine readable result is authoritative; prose below gives explicit scope.
 parts=[];web=[]
 def heading(t):parts.append('## '+t+'\n');web.append('<h2>'+html.escape(t)+'</h2>')
 def para(t):parts.append(t+'\n');web.append('<p>'+html.escape(t)+'</p>')
 def addtable(h,r):m,t=table(h,r);parts.append(m);web.append(t)
 heading('先看结论')
 para(f'第一轮共完成{len(rows)}个独立进程实验。每次均加载全部145329条真实奖励记录；查询和更新为公开构造的工作负载。没有部署链上交易。')
 for b in ['greedy','two_swap']:
  x=metrics['vs_'+b];para(f"联合搜索与{CN[b]}同条件比较{x['pairs']}组：传输更少{x['less_wire']}组，相同{x['same_wire']}组，更多{x['more_wire']}组；耗时比的中位数为{x['median_wall_ratio']:.2f}倍。")
 para(f"相对强贪心，联合搜索最大的总传输节省也只有{metrics['vs_greedy']['max_wire_saved_percent']:.3f}%。这轮结果不支持把当前联合搜索作为主性能创新。")
 heading('一个可直接对照的实际结果')
 para('重叠任务、种子17、96批×16条，无压缩。有界方法最多保留64项；三个无界缓存明确列出实际内存。任务耗时包含客户端初始化、规划、维护和本地收发，不含共同的数据读取/服务器建树；完整冷启动时间另在CSV。')
 sample=[r for r in rows if r['trace']=='bundles' and r['seed']==17 and r['compression']=='none' and r['pool_size']==10 and r['capacity'] in [0,64]]
 addtable(['方法','总传输 KiB','任务耗时 ms','其中规划 ms','缓存 KiB'],[[CN[m],f"{next(r['wire_bytes'] for r in sample if r['method']==m)/1024:.2f}",f"{next(r['task_wall_ms'] for r in sample if r['method']==m):.2f}",f"{next(r['planning_ms'] for r in sample if r['method']==m):.2f}",f"{next(r['cache_bytes'] for r in sample if r['method']==m)/1024:.2f}"] for m in ORDER])
 heading('真实付出了哪些费用')
 para('统计实际带长度头的请求和响应字节，包括首次下载、缓存位置通知、更新证明和记录。gzip/zstd实际编码和解码；规划与维护真实计时。全量缓存只下载真实叶摘要，补齐和内部节点本地计算；全树更新只改受影响节点，不扫描/复制整棵缓存。')
 para('socketpair是在本机进程内客户端/服务器线程之间的实际传输，不是公网实验。socket往返已包含服务器工作，阶段时间不能再次相加。峰值RSS包含服务器记录、树、客户端、临时分配及Python解释器；缓存KiB是对象大小估计，不能当成纯客户端进程峰值。')
 heading('动态更新结果')
 sub=[r for r in rows if r['trace']=='updates' and r['seed']==17 and r['compression']=='none' and r['pool_size']==10 and r['capacity'] in [0,64]]
 addtable(['方法','更新传输 KiB','更新耗时 ms','全任务耗时 ms'],[[CN[m],f"{next(r['update_wire_bytes'] for r in sub if r['method']==m)/1024:.2f}",f"{next(r['update_wall_ms'] for r in sub if r['method']==m):.2f}",f"{next(r['task_wall_ms'] for r in sub if r['method']==m):.2f}"] for m in ORDER])
 para('每条更新轨迹5次、每次8个地址，桥用户奖励和总奖励各增加1个整数单位。这是故障/更新回放，不是Hop发生过的历史。旧根证明与新记录一起推导新根，并与实验可信渠道给定的新根一致后才维护缓存。不同方法的最终根全部一致。')
 heading('图表')
 for img,alt in [('comparison.png','四类查询的传输和耗时'),('amortization.png','1024批任务中的真实累计传输'),('memory.png','缓存估计和整个进程峰值内存')]:
  parts.append(f'![{alt}]({img})\n');web.append(f'<figure><img src="{img}" alt="{alt}"><figcaption>{alt}</figcaption></figure>')
 heading('对照强度与边界')
 para('贪心、两项交换、联合搜索共用精确费用器、历史窗口和候选池。另测8/12项池、4096项缓存、无小池限制的一换一贪心，以及gzip/zstd。无界工作集缓存只保存已经验证的节点，不预知未来；全量缓存则明确支付完整初始化。')
 para('这些是可核对的机制实现，不是PICKLE、RainBlock或Utreexo作者完整代码复现。当前证明的是指定记录属于给定根，不证明Hop数据本身真实完整，不做身份识别，不提供查询全集完整性证明。实验根、叶编码和工作负载均为自建。两个主种子和单次运行不足以作稳定公网延迟或统计显著性结论。')
 para('按需全保留也有实现局限：均匀长查询中，未命中时的当前Python核验实现会处理大量已有缓存，造成约118秒的任务耗时。不能把这个实现瓶颈说成所有工作集缓存都慢，也不能据此宣称我们胜过成熟实现。')
 heading('下一步怎么选')
 para('当前这版联合搜索先停在实验对照里，不作为主推方案，也不为它大规模扩采奖励表。它花了更多时间，换来的传输节省太少。保留已经实现的独立核验、更新回放和统一计费程序，下一步的改进先围绕减少反复评分和缓存维护费用来设计，并继续同时比较强贪心、两项交换和简单缓存。这里只指出已测出的开销来源，还没有证明新的优化收益。')
 para('需要补的数据是：真实用户是否反复查同一批记录、记录多久更新、客户端究竟能放多少缓存。这些信息用于确定系统实际需要解决什么问题。Hop这张表足够做本轮记录规模测试，但只有地址和奖励，不能替代访问日志。博士的链上链下核验方向可以保留；这轮否定的是昂贵的组合枚举值得采用这一具体假设。')
 heading('复核与下载')
 parts.append('[全部数值CSV](summary.csv) · [同条件逐对比较](paired-comparisons.csv) · [检查结果](audit.json) · [实验设计](../docs/BENCHMARK.md)\n')
 web.append('<p><a href="summary.csv">全部数值CSV</a> · <a href="paired-comparisons.csv">同条件逐对比较</a> · <a href="audit.json">检查结果</a> · <a href="../docs/BENCHMARK.md">实验设计</a></p>')
 (out/'REPORT.md').write_text('# Hop 第一轮实测\n\n'+'\n'.join(parts))
 css='body{font-family:system-ui,-apple-system,sans-serif;max-width:1050px;margin:40px auto;padding:0 22px;color:#18232b;background:#fafbf8;font-size:19px;line-height:1.75}h1{font-size:36px}h2{font-size:26px;margin-top:2em}table{border-collapse:collapse;width:100%;font-size:16px}td,th{padding:9px;border-bottom:1px solid #d5dcd9;text-align:left;white-space:nowrap}th{background:#d5ec91}.scroll{overflow-x:auto}img{width:100%;height:auto}figure{margin:20px 0}figcaption{font-size:16px;color:#50605a}a{color:#176e55}'
 (out/'report.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Hop第一轮实测</title><style>'+css+'</style><main><h1>Hop 第一轮实测</h1>'+''.join(web)+'</main></html>')
 print(json.dumps(metrics,indent=2))

if __name__=='__main__':main()
