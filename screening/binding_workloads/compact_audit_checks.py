"""Reference vector and packet-boundary rejection checks for the new compact arm."""
import json
from hashlib import sha256
from hmac import digest
from unittest.mock import patch

from screening.daily_binding import auth, replay as r
from . import compact_audit as audit, page4k_index as ix


def main():
    layers = auth._levels([sha256(bytes([i])).digest() for i in range(16)])
    leaves = (2,3,8,13)
    coords = [(0,9),(0,12),(1,0),(1,5),(1,7),(2,1)]
    assert audit.siblings(leaves,16) == coords
    assert auth._frontier(layers,leaves,16) == b"".join(layers[d][i] for d,i in coords)
    keys = [i.to_bytes(20,"big") for i in (10,20,30,40)]
    state = ix.Index({k:i+1 for i,k in enumerate(keys)})
    absent=(15).to_bytes(20,"big")
    requested=(keys[0],absent,keys[3])
    row=r.Row(20,1,2,"","query",requested,(),(1,0,4))
    signed=row.version()+state.root
    original_reader=r.Reader
    modes=("intact","corrupt_sibling","wrong_position_valid_mac","wrong_mac","truncated","trailing",
           "stale_skip","bad_digest_reference")
    result=[]
    for mode in modes:
        saw=[]
        def reader(data):
            if data.startswith(signed):
                saw.append(data)
                if mode=="corrupt_sibling":
                    data=data[:-1]+bytes([data[-1]^1])
                elif mode=="wrong_position_valid_mac":
                    other=(row.b+1).to_bytes(4,"big")+data[4:len(signed)]
                    data=other+digest(r.KEY,r.DOMAIN+other,"sha256")+data[len(signed)+32:]
                elif mode=="wrong_mac":
                    data=data[:len(signed)]+bytes([data[len(signed)]^1])+data[len(signed)+1:]
                elif mode=="truncated":
                    data=data[:-1]
                elif mode=="trailing":
                    data+=b"!"
                elif mode=="stale_skip":
                    data=data[:len(signed)+32]+b"\x01"
                elif mode=="bad_digest_reference":
                    # One page, four records, ranks 0,1,3 opened. Five sibling
                    # hashes (one page leaf and four page-to-shard nodes).
                    at=len(signed)+32+1+1+8+3*(4+20+1+1)
                    assert data[at]==0
                    data=data[:at]+b"\x01\xff\xff"+data[at+33:]
            return original_reader(data)
        try:
            with patch.object(r,"Reader",reader):
                audit.exchange("batch-cache",audit.setup("batch-cache"),row,state)
        except ValueError as e:
            if mode=="intact":
                raise
            result.append({"case":mode,"result":"rejected","reason":str(e)})
        else:
            assert mode=="intact",mode
            result.append({"case":mode,"result":"accepted"})
        assert len(saw)==1
    with ix.codec():
        sizes = {}
        for arm in audit.ARMS:
            packet,peak = audit.exchange(arm,audit.setup(arm),row,state)
            sizes[arm] = {k:packet[k] for k in ("request_B","reply_B")}
    sample = {"queried_20B_addresses_as_integers":[10,15,40], "page_records":[10,20,30,40],
              "opened_positions":[0,1,3], "answers":[1,0,4],
              "batch_request_fields_B":{"position":12,"flags":1,"key_count":2,"keys":60},
              "batch_reply_fields_B":{"signed_position_root_and_mac":76,"skip_flag":1,
                    "page_cardinality_and_opened_count":8,"three_opened_records":78,
                    "one_in_page_sibling":32,"four_page_to_shard_siblings":128,
                    "eight_shard_to_root_siblings":256}, "actual_wire":sizes}
    assert sum(sample["batch_request_fields_B"].values()) == sizes["batch"]["request_B"]
    assert sum(sample["batch_reply_fields_B"].values()) == sizes["batch"]["reply_B"]
    path=r.ROOT/"results/compact-audit/farcaster-verifier-checks.json"
    path.write_text(json.dumps({"paper_figure7_frontier":coords,"independent_paths_B":512,"joint_frontier_B":192,
        "three_key_fixture":sample,"protocol":"caller discards both endpoint caches on rejection","tests":result},indent=2)+"\n")
    print(path)


if __name__=="__main__":
    main()
