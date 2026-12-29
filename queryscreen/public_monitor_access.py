"""Validate observed EQTY jobs and derive Uniswap Labs logical requests from stored CI logs."""
import csv
import json
import re
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / 'data/raw/real-access/public-monitor'
TARGETS = ['0x163c5e051049e92915017fe7bb9b8ce6182bcbb1', '0x6460d14dbaeb27aefec8ebef85db35defa31c3b9',
           '0x27213e28d7fda5c57fe9e5dd923818dbccf71c47']
USDC = '0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48'


def lines(name):
    return [json.loads(line) for line in (OUT/name).read_text().splitlines()]


def write_csv(name, rows):
    with (OUT/name).open('w', newline='') as f:
        writer = csv.DictWriter(f,fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def main():
    comments = lines('uniswap-ci-comments.jsonl')
    all_comments = lines('uniswap-pr4162-comment-index.jsonl')
    assert {j['id'] for j in comments} == {j['id'] for j in all_comments if j['head']=='The uniswap-lab.ts adapter exports:'}
    records = []
    for j in comments:
        body = j['body']
        endpoints = re.findall(r'(?:Start|End) Date:\s*([^\n]+)',body)
        start,end = [int(parsedate_to_datetime(s).timestamp()) for s in endpoints]
        assert end-start==86400
        assert 'The uniswap-lab.ts adapter exports:' in body and 'Unable' not in body and 'ERROR' not in body.upper()
        result = re.search(r'\n\s*ethereum\s*\|\s*([\d.]+(?: k)?)\s*\|',body)
        assert result
        records.append(dict(comment=j['id'],posted=j['created_at'],start=start,end=end,lookup_start=start-1,lookup_end=end-1,
                       chain=1,tokens=USDC,q=len(TARGETS),addresses='|'.join(TARGETS),reported_eth_usd=result[1],url=j['html_url']))
    write_csv('uniswap-queries.csv',records)
    fallback = {r['timestamp_requested']:r['response']['height']
                for r in json.loads((OUT/'uniswap-fallback-times.json').read_text())}
    # Every candidate PR checkout has the same logical Ethereum query, although
    # the archived comments do not identify the original CI checkout by SHA.
    access = [dict(comment_id=r['comment'], execution_receipt=r['url'], posted_at=r['posted'],
                   source_commit='ead5ebf72234b79e5a3c0ba19e5ee6d8287fe2e0',
                   start_ts=r['start'], end_ts=r['end'], pr=4162, recipients=TARGETS, token_addresses=[USDC],
                   ethereum_summary=r['reported_eth_usd'], ethereum_success=True,
                   from_block=fallback[r['lookup_start']], to_block=fallback[r['lookup_end']],
                   bounds_source='Reconstruction via published fallback time-to-height API; original SDK bounds were not logged')
              for r in records]
    (OUT/'uniswap-access.json').write_text(json.dumps(access, indent=2)+'\n')
    runs = lines('eqty-runs.jsonl')
    commits = lines('eqty-output-commits.jsonl')
    by_parent = {j['parents'][0]:j for j in commits}
    assert len(by_parent)==len(commits)==len(runs)
    outputs = []
    for r in runs:
        c = by_parent[r['head_sha']]
        assert r['conclusion']=='success' and r['event']=='schedule' and r['run_attempt']==1
        assert r['run_started_at']<=c['at']<=r['updated_at']
        outputs.append(dict(run=r['id'],started=r['run_started_at'],completed=r['updated_at'],commit=c['sha'],
                            address='0x2bc456799f3cf071b10ce7216269471e0a40381a',q=1,token='0xdac17f958d2ee523a2206206994597c13d831ec7',
                            url=r['html_url']))
    write_csv('eqty-schedule.csv',outputs)
    series=json.loads((OUT/'uniswap-production-series.json').read_text())
    sep=[(t,j['Ethereum']['Uniswap Labs']) for t,j in series['totalDataChartBreakdown'] if 'Ethereum' in j and
         datetime.fromtimestamp(t,timezone.utc).strftime('%Y-%m')=='2025-09']
    assert len(set(t for t,_ in sep))==len(sep)==30
    summary=dict(uniswap_pr4162_comments=len(all_comments),uniswap_success_logs=len(records),uniswap_queries_q3=len(records),
        uniswap_production_september_2025_daily_ethereum_outputs=len(sep),
        uniswap_positive_september_daily_outputs=sum(v>0 for _,v in sep),
        eqty_october_2026_runs=len(runs),eqty_matched_snapshots=len(commits))
    (OUT/'summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(summary)


if __name__ == '__main__':
    main()
