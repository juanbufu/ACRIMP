"""Recover the published Ethereum PrizePool logical computeWinners calls for 2026 H1."""
import concurrent.futures
import json
from pathlib import Path
import re
import time
import urllib.request

OUT = Path(__file__).parent
REPO = 'GenerationSoftware/pt-v5-winners'
HEAD = '6a16853aaa738482b4e0f2833f0c9bff87c01441'
POOL = '0x7865d01da4c9ba2f69b7879e6d2483ab6b354d95'
DRAWS = f'winners/vaultAccounts/1/{POOL}/draw'
BASE = f'https://raw.githubusercontent.com/{REPO}'
API = f'https://api.github.com/repos/{REPO}'


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return r.read()
        except OSError:
            if attempt == 3:
                raise
            time.sleep(attempt + 1)


def fetch(path, url):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        data = get(url)
        path.write_bytes(data)
    return path.read_bytes()


def save(name, obj):
    (OUT / name).write_text(json.dumps(obj, separators=(',', ':')) + '\n')


def main():
    commits = json.loads(fetch(OUT / 'h1-commits.json', f'{API}/commits?path={DRAWS}&sha={HEAD}&since=2026-01-01T00:00:00Z&until=2026-06-30T23:59:59Z&per_page=100'))
    assert len(commits) < 100
    draws = []
    for commit in reversed(commits):
        sha = commit['sha']
        draw = int(re.fullmatch('Add mainnet winner results for Ethereum Mainnet draw #(\\d+)', commit['commit']['message']).group(1))
        root = OUT / 'raw' / str(draw)
        url = f'{BASE}/{sha}/{DRAWS}/{draw}/'
        workflow = fetch(root / 'workflow.yml', f'{BASE}/{sha}/.github/workflows/cron.ethereum-mainnet.yml').decode()
        version = re.search('CLI_VERSION: "([0-9.]+)"', workflow).group(1)
        assert 'ptv5 utils compileWinners' in workflow and 'max-parallel: 1' in workflow
        status = json.loads(fetch(root / 'status.json', url + 'status.json'))
        winners = json.loads(fetch(root / 'winners.json', url + 'winners.json'), object_pairs_hook=dict)
        assert status['status'] == 'SUCCESS' and len(winners) == status['meta']['numVaults']

        def download(vault):
            packet = json.loads(fetch(root / (vault + '.json'), url + vault + '.json'))
            assert packet['prizePoolAddress'].lower() == POOL and int(packet['chainId']) == 1
            assert packet['vaultAddress'].lower() == vault and packet['winners'] == winners[vault]
            keys = [a.lower() for a in packet['userAddresses']]
            hits = [r['user'].lower() for r in packet['winners']]
            assert len(set(keys)) == len(keys) and len(set(hits)) == len(hits) and set(hits) <= set(keys)
            return dict(vault=vault, addresses=keys, winners=[dict(user=r['user'].lower(), prizes=r['prizes']) for r in packet['winners']])
        with concurrent.futures.ThreadPoolExecutor(12) as pool:
            vaults = list(pool.map(download, winners))
        assert sum(len(v['addresses']) for v in vaults) == status['meta']['numAccounts']
        draws.append(dict(draw=draw, sha=sha, cli=version, created_at=status['createdAt'], updated_at=status['updatedAt'], vaults=vaults))
        print(draw, version, [len(v['addresses']) for v in vaults], flush=True)
    assert [d['draw'] for d in draws] == list(range(18, 24))
    save('trace.json', dict(chain=1, pool=POOL, draws=draws))


if __name__ == '__main__':
    main()
