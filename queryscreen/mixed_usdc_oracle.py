"""Hindsight lower bound on wire bytes under the same one-directory protocol."""
from queryscreen.mixed_usdc import Client, METHODS, addr, run_one


def optimum(trace, methods):
    # A boundary response keeps the old directory. Every other action installs one.
    dp = {None: 0}
    versions = {s.anchor: s for _,s,_ in trace}
    prev = None
    for call,s,keys in trace:
        tx = addr(call['hash'])
        prev_manifest,prev_keys = prev if prev else (b'',())
        costs = {}
        next_dp = {}
        for state, spent in dp.items():
            for m in methods:
                cache = state if state and state[0]==m else None
                signature = (m,cache)
                if signature not in costs:
                    client = Client(manifest=prev_manifest,last_keys=prev_keys)
                    if cache:
                        old = versions[cache[1]]
                        idx = METHODS.index(m)-1
                        client.slot, client.directory_root = cache
                        client.directory = old.dirs[m][0]
                        client.directory_digest = old.manifest[36+32*idx:68+32*idx]
                    wire,used,_,_ = run_one(s,keys,tx,client,m)
                    costs[signature] = wire,used
                wire,used = costs[signature]
                after = state if used in ('boundary','result-ref') else (m,s.anchor)
                next_dp[after] = min(next_dp.get(after,float('inf')), spent+wire)
        dp = next_dp
        prev = s.manifest,keys
    return min(dp.values())
