"""Recover observed target-list queries from AML Roaster CI, one fixed week.

Usage: python -m queryscreen.public_monitor_aml REPOSITORY STAGING
STAGING contains aml-runs-week.tsv and one gh run view --log per id in aml-week-logs/.
"""
import ast
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'data/raw/real-access/public-monitor/aml-actions'


def git_file(repo, sha, name):
    return subprocess.check_output(['git', '-C', str(repo), 'show', f'{sha}:{name}'], text=True)


def read_run(repo, staging, row):
    run, event, head, started, ended, conclusion = row.split('\t')
    log = (staging/'aml-week-logs'/f'{run}.log').read_text()
    checkout = re.search(r'git log -1 --format=%H\n[^\n]+? ([0-9a-f]{40})\n', log)[1]
    assert checkout == head
    source = git_file(repo, checkout, 'roaster.py')
    tree = ast.parse(source)
    watch = next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == 'WATCHED_ADDRESSES' for t in node.targets))
    addresses = list(watch)
    previous = json.loads(git_file(repo, checkout, 'reports/scan_state.json'))['last_scanned_block']
    assert 'get_token_transfers(address, addr_start, latest)' in source
    assert 'addr_start = max(addr_last + 1, default_start)' in source
    default, latest = map(int, re.search(r'\[SCAN\] Default window: blocks (\d+)-(\d+)', log).groups())
    planned, total, start = map(int, re.search(r'\[SCAN\] Watched batch: (\d+)/(\d+) addresses from index (\d+)', log).groups())
    assert total == len(addresses)
    findings = re.search(r'Findings count: (\d+)', log)
    complete = ' — Scan complete' in log
    assert complete == bool(findings)
    checks = list(re.finditer(r'\[SCAN\] Checking (.+?) \((0x[0-9a-fA-F]+)\.\.\.\)', log))
    queries = []
    for index, match in enumerate(checks):
        address = addresses[(start+index) % total]
        assert address.startswith(match[2]) and watch[address]['label'] == match[1]
        segment = log[match.end():checks[index+1].start() if index+1 < len(checks) else None]
        if address not in previous:
            backfill = re.search(r'\[BACKFILL\].*?last ([\d,]+) blocks', segment)
            assert backfill
            lo = max(1, latest-int(backfill[1].replace(',', ''))+1)
        else:
            lo = max(previous[address]+1, default)
            catchup = re.search(r'\[CATCHUP\] Last scanned at (\d+), continuing from (\d+)', segment)
            if catchup:
                assert list(map(int,catchup.groups())) == [previous[address],lo]
        data = re.search(r'\[DATA\] (\d+) ETH txs, (\d+) token transfers', segment)
        returned = complete or index+1 < len(checks) or bool(data)
        queries.append(dict(address=address, from_block=lo, to_block=latest,
                            fetched_calls_returned=returned,
                            reported_transfers=int(data[2]) if data else (0 if returned else None)))
    assert 0 < len(queries) <= planned
    evidence = [line for line in log.splitlines() if re.search(
        r'\[SCAN\] (Default window|Watched batch|Checking|Time budget)|\[BACKFILL\]|\[CATCHUP\]|\[DATA\] |Findings count:| — Scan complete|##\[error\]The operation was canceled', line)]
    return dict(run_id=int(run),receipt=f'https://github.com/hash02/aml-roaster/actions/runs/{run}',
                started_at=started, ended_at=ended, trigger=event, workflow_conclusion=conclusion,
                source_commit=checkout, master_n=total, planned=planned, start_index=start,
                default_start=default, to_block=latest, observed_check_lines=len(checks),
                confirmed_token_fetches=sum(q['fetched_calls_returned'] for q in queries),
                scan_stage_completed=complete, findings_count=int(findings[1]) if findings else None,
                queries=queries), dict(run_id=int(run), lines=evidence)


def main(repo, staging):
    rows = [read_run(repo, staging, line) for line in (staging/'aml-runs-week.tsv').read_text().splitlines()]
    rows.sort(key=lambda pair: pair[0]['started_at'])
    assert len({r['run_id'] for r,_ in rows}) == len(rows) == 48
    for index, name in enumerate(['executions.jsonl', 'evidence.jsonl']):
        (OUT/name).write_text(''.join(json.dumps(pair[index], ensure_ascii=False)+'\n' for pair in rows))
    runs = [r for r,_ in rows]
    completed = [r for r in runs if r['scan_stage_completed']]
    hist = lambda rs, attr: dict(sorted(Counter(r[attr] for r in rs).items()))
    stats = dict(observed_actions=len(runs), workflow_conclusions=hist(runs,'workflow_conclusion'),
                 completed_scans=len(completed), completed_workflow_conclusions=hist(completed,'workflow_conclusion'),
                 complete_findings_zero=sum(r['findings_count']==0 for r in completed),
                 completed_q=hist(completed, 'confirmed_token_fetches'),
                 incomplete_scans=len(runs)-len(completed),
                 incomplete_visible_checks=hist([r for r in runs if not r['scan_stage_completed']], 'observed_check_lines'),
                 week_source_observed_token_fetch_lower_bound=sum(r['confirmed_token_fetches'] for r in runs),
                 week_source_possible_token_fetch_upper_bound=sum(r['confirmed_token_fetches'] if r['scan_stage_completed']
                                                                 else r['planned'] for r in runs))
    (OUT/'summary.json').write_text(json.dumps(stats,indent=2)+'\n')
    print(stats)


if __name__ == '__main__':
    main(*(Path(s) for s in sys.argv[1:]))
