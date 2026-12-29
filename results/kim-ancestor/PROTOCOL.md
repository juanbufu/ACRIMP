# Frozen comparison: verified ancestors, with or without side-branch depth selection

This is a comparison of two implementations inside our Farcaster replay. It does
not reproduce the workload or measure the original software in Kim et al.
Both arms use the same ancestor rule and directory encoding family; only how required side branches are supplied may change. Label the first arm
“verified-ancestor port” and the second “port + ACRIMP side selection”.
Do not label the difference “ACRIMP versus the original Kim system.”

* Use exactly the ordered input, updates, reversions, index and answer checks
  in [the monthly benchmark](../cache-lifetime/data-manifest.json).
  Blocks [112034650, 113330650); 66,513 queries, 66,734 key reads, 15,290 write
  groups. Preserve multi-key calls, caller partitioning, and the 4 KiB page codec.
* One 1 MiB persistent cache per observed caller. Drop caller sessions and sender
  cache at each 43,200-block day boundary (29 purges). No tuning by day or caller.
* A switch is a query by the same caller whose previous and current queries
  each ask for one key, and the keys differ. Preserve history across day
  boundaries for this workload label, even though proof material expires.
  Full month = 66,513 queries; switch subset = 35,654 queries.
* Also report the previously identified signature validator (33,784 queries,
  of which 3,590 switches), caller and filter exactly as in [service.py](../cache-lifetime/service.py). No caller is filtered out before replay.
* Count actual request plus reply bytes; both arms must verify accepted packets
  against the same trusted state and match the authenticated answer of every
  query. Verify the ordered root/answer digest and raw query labels against the
  existing month before reporting. No assumed free extra wire hints.
* Three sequential pairs in A/B, B/A, A/B order; no concurrent benchmark
  workers. Elapsed CPU is the process CPU clock covering both endpoints. Full
  month includes index initialization, committed/tentative/rollback updates,
  cache setup/reset and exchanges. Switch CPU counts only those query exchanges;
  do not assign common setup/update to a subset. Excludes input/ledger I/O.
* Report the original port and modified port separately: request bytes, reply
  bytes, total, saved fraction (relative to the ancestor-only arm), and median
  paired CPU difference. Show each repetition; treat small CPU differences as
  descriptive, not statistically established. No prespecified positive outcome.
* Preserve a sequential wire ledger per arm in every paired run. All three
  runs must give identical wire digests for a given arm. Do not compare elapsed
  CPU to a different environment or an earlier timing batch.

Both arms apply verified-ancestor truncation within the same eight-level
directory. For ancestor stopping, retain at most one actually received and
verified witness per level, bound to its verified root. Do not augment Kim's
ancestor rule with a cache of all computed path nodes. Baseline: send all ordinary
required side witnesses to the anchor (no separate exact-position suppression).
Treatment: use the same cache of one received witness per depth. For a
required side branch, allow the transmitted digest to move down when exactly
one child matches an available cached witness. Rebuild the branch using that
witness. Do not grant this arm a second directory cache of all computed nodes.
The comparison isolates the effect of adding this choice under these cache
and ancestor rules; it does not measure the whole ACRIMP system. The tree and
within-shard and answer layers are otherwise held fixed. Neither arm changes the committed tree.
Record the number of non-root anchor stops and descended side roots in an
untimed diagnostic replay, separately from CPU and packet-size measurements.

Wire for the direct rule: one D tag followed by the 32-byte digests in canonical
required-branch order. Side arm uses this identical encoding when it does not
descend. When it does, also charge its directory bitmap and one depth byte per
changed branch (S tag instead of D). In both arms each received digest occupies
the slot for its own level; when more than one is received at a level the last
one in canonical order wins. The lower proof and answer codecs are identical.
