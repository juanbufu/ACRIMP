"""Small correctness/readiness screen, not a deployed proof protocol.

Trusted manifests are built by the test oracle from full queries. An untrusted
server cannot certify its own answer. Signing, chain anchoring and proof generation
are not implemented; all comparisons share this explicit trust boundary.
"""
import hashlib
import json


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def build_manifest(request, dependencies, rows):
    return {'request': request, 'dependencies': dependencies, 'result_digest': digest(rows), 'count': len(rows)}


def verify(request, trusted_manifest, authenticated_receipts, rows):
    # Receipts and manifest must come from an independently authenticated channel.
    return (request == trusted_manifest['request']
            and all(authenticated_receipts.get(k) == v for k, v in trusted_manifest['dependencies'].items())
            and len(rows) == trusted_manifest['count']
            and digest(rows) == trusted_manifest['result_digest'])


def readiness(method, dependencies, arrivals):
    keys = arrivals if method == 'global_barrier' else dependencies
    return max(arrivals[k] for k in keys)


def verify_bucket_join(request, trusted, directory, list_packet, event_packet):
    """Verify source buckets, then execute the complete selected-address JOIN.

    The independently trusted source context contains NO query-result digest.
    Directory and full list are initial client state charged by the microbenchmark.
    """
    from acrimp.core import verify_response, decode_response
    for key in ['chain_id','block_upper','list_version']:
        if request[key] != trusted[key]:
            raise ValueError('requested source context mismatch')
    if digest(directory) != trusted['directory_digest']:
        raise ValueError('wrong address directory')
    verify_response(list_packet, trusted['list_base'], bytes.fromhex(trusted['list_root']),0,[0],{})
    names = set(json.loads(decode_response(list_packet)[2][0]))
    targets_addresses = sorted(set(request['addresses']) & names)
    index = {address:i for i,address in enumerate(directory)}
    if not all(a in index for a in targets_addresses):
        raise ValueError('requested address outside committed universe')
    targets = [index[a] for a in targets_addresses]
    verify_response(event_packet,trusted['event_base'],bytes.fromhex(trusted['event_root']),0,targets,{})
    buckets = decode_response(event_packet)[2]
    result=[]
    for i,address in zip(targets,targets_addresses):
        bucket=json.loads(buckets[i])
        if bucket['address'] != address:
            raise ValueError('misbound bucket address')
        for row in bucket['events']:
            if row['chain_id'] != request['chain_id'] or row['to'].lower()!=address or row['block_number']>request['block_upper']:
                raise ValueError('invalid bucket context')
        result.extend(bucket['events'])
    return sorted(result,key=lambda e:(e['block_number'],e['transaction_hash'],e['log_index']))
