"""Audit both idOf slots inside every failed recover call in this pilot.

Raw opcode logs are retained compressed in work/daily-trace/failure. The
published compact audit includes authenticated slot preimages, opcode PCs,
instruction indexes and returned words (independent archive RPC observation).
"""
import concurrent.futures
import gzip
import json
import subprocess
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORK = HERE.parents[2] / 'work/daily-trace/failure'
URL = 'https://optimism.api.onfinality.io/public'
ALTERNATE = 'https://optimism-mainnet.gateway.tatum.io'
REGISTRY = '0x00000000fc6c5f01fc30151999387bb99a9f489b'
IDOF_SLOT = 9
SIGNATURE = '0x2a42ede3'
FAIL = '0x8baa579f'


def storage_key(address):
    key = bytes.fromhex(address[2:]).rjust(32, b'\0') + IDOF_SLOT.to_bytes(32, 'big')
    digest = subprocess.check_output(['openssl', 'dgst', '-keccak-256', '-binary'], input=key)
    return int.from_bytes(digest, 'big')


def census():
    records = []
    for line in gzip.open(HERE/'call-census.jsonl.gz', 'rt'):
        b = json.loads(line)
        for frame in b['traces']:
            if frame['action']['input'][:10] != SIGNATURE or not frame['error']:
                continue
            txi = frame['transactionIndex']
            tx = next(x for x in b['transactions'] if x['transactionIndex'] == txi)
            assert tx['status'] == 0 and frame['result']['output'] == FAIL
            records.append((b['header']['number'], tx['hash'], frame))
    return records


def fetch(transaction):
    file = WORK / (transaction + '.json.gz')
    if not file.exists():
        request = dict(jsonrpc='2.0', id=1, method='debug_traceTransaction',
                       params=[transaction, dict(disableMemory=True, disableStack=False,
                                                 disableStorage=True, timeout='15s')])
        time.sleep(1)
        args = ['curl', '-fsSL', '--compressed', '--retry', '1', '--max-time', '35',
                '-H', 'Content-Type: application/json', '--data', json.dumps(request), URL]
        for endpoint in [URL, ALTERNATE]:
            response = subprocess.run(args[:-1] + [endpoint], capture_output=True)
            if response.returncode == 0:
                reply = json.loads(response.stdout)
                if 'structLogs' in reply.get('result', {}):
                    break
        else:
            raise RuntimeError('archive opcode endpoints unavailable: ' + transaction)
        assert reply['result']['failed']
        file.write_bytes(gzip.compress(json.dumps(reply['result']).encode(), mtime=0))
    return json.loads(gzip.decompress(file.read_bytes()))['structLogs']


def audit(job):
    block, tx, frame = job
    args = frame['action']['input'][10:]
    addresses = ['0x'+args[i+24:i+64] for i in (0, 64)]
    slots = [storage_key(a) for a in addresses]
    logs = fetch(tx)
    calls = []
    reads = []
    for i, step in enumerate(logs[:-1]):
        if step['op'] not in ('CALL', 'STATICCALL', 'DELEGATECALL'):
            continue
        if int(step['stack'][-2], 16) != int(REGISTRY, 16):
            continue
        d = step['depth'] + 1
        j = i+1
        while j < len(logs) and logs[j]['depth'] >= d:
            s = logs[j]
            if s['depth'] == d and s['op'] == 'SLOAD':
                slot = int(s['stack'][-1],16)
                if slot in slots:
                    assert logs[j+1]['depth'] == d
                    reads.append(dict(address=addresses[slots.index(slot)], key=f'0x{slot:064x}',
                                      instruction=j, pc=s['pc'], depth=d,
                                      fid=int(logs[j+1]['stack'][-1],16)))
            j += 1
        calls.append(dict(first=i+1, last=j-1, frame_exit=logs[j-1]['op']))
    assert len(calls) == 1 and calls[0]['frame_exit'] == 'REVERT'
    assert [r['address'] for r in reads] == addresses
    assert reads[0]['fid'] and reads[1]['fid'] == 0
    return dict(block=block, tx=tx, trace_address=frame['traceAddress'], tx_index=frame['transactionIndex'],
                selector=SIGNATURE, returned_error=FAIL, registry_frame=calls[0], id_of_reads=reads)


if __name__ == '__main__':
    WORK.mkdir(parents=True, exist_ok=True)
    jobs = census()
    assert len(jobs) == 16
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        results = list(pool.map(audit, jobs))
    document = dict(opcode_rpc_endpoints=[URL, ALTERNATE], query='debug_traceTransaction, stack on, storage and memory off',
                    registry=REGISTRY, slot_rule='keccak256(leftpad32(address) || uint256be(9))',
                    interpretation='Direct opcode observation at registry call depth. FID taken from successor stack after SLOAD. Every transaction reverted, hence no persistent writes.',
                    transactions=results)
    (HERE/'failure-audit.json').write_text(json.dumps(document, indent=2)+'\n')
    print(f'{len(results)} failed frames, {sum(len(r["id_of_reads"]) for r in results)} direct idOf reads')
