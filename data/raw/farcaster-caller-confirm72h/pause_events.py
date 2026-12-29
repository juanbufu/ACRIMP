"""Reconcile Pausable administrative transitions, which do not touch the idOf table."""
import subprocess

def topic(signature):
    raw = subprocess.check_output(["openssl", "dgst", "-keccak-256", "-binary"], input=signature.encode())
    return "0x" + raw.hex()

PAUSE_EVENTS = {topic("Paused(address)"): "pause", topic("Unpaused(address)"): "unpause"}

def mapping_logs(blocks, events, methods):
    observed = []
    for block in blocks:
        hashes = {t["transactionIndex"]: t["hash"] for t in block["transactions"]}
        for f in block["traces"]:
            name = methods.get(f["action"]["input"][:10])
            if name in PAUSE_EVENTS.values():
                assert not f.get("error")
                observed.append((hashes[f["transactionIndex"]], name, f["action"]["from"].lower()))
    admin = [e for e in events if e["topics"][0] in PAUSE_EVENTS]
    assert observed == [(e["transactionHash"], PAUSE_EVENTS[e["topics"][0]], "0x"+e["data"][-40:].lower()) for e in admin]
    return [e for e in events if e["topics"][0] not in PAUSE_EVENTS]
