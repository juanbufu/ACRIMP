# Farcaster 4 KiB physical pages, 1 MiB of verifier storage per session

From the project root on the recorded Apple M5 with CPython 3.14.3:

```sh
for rep in 0 1 2; do
  .venv/bin/python -m screening.binding_workloads.hybrid_farcaster4k "$rep" &
done
wait
.venv/bin/python -m screening.binding_workloads.hybrid_farcaster4k summary
```

Each repetition rotates the starting arm per query in one process. Three independent processes run concurrently. Each arm sees the identical 60,634 queries, 60,865 keys, 25 cold caller sessions and 14,246 ordered edit groups. The physical index uses 16 pages per top-level shard. The client-side persistent cache limit is 1,048,576 B. These are separate parameters. Resident whole-table feasibility is checked before every read and member counts against the trace after every edit. Its smallest full **wire payload** is also logged; verifier working memory and publisher storage are outside the persistent cache cap.

* `farcaster-N-queries.csv.gz` records the actual bidirectional application bytes and full two-sided query process CPU for each arm and read. The client and server probe columns are inner timers only; release/setup, publisher subscription and routing can lie outside those inner probes. They are not summed for the headline CPU.
* `farcaster-N.csv` adds common publisher index construction, every state update, session initialization, method-specific publisher metadata initialization and maintenance to the complete exchange CPU. Each method pays its own root/index construction and maintenance once. Input parsing, CSV I/O and independent validation are outside the timer. No network or lower-layer framing is measured.
* `farcaster-summary.csv` uses the method in the row as denominator for `saved_vs_arm_pct`; positive values favor the historical-byte selector (`rent`). `rent_minus_arm_ms` is the median of the three within-replicate total-CPU differences; a negative value means rent used less CPU. `compact-whole` and `compact-frontier` concern the directory proof policy; neither transfers the complete key/value roster. The whole-table fixed protocol is infeasible on this trace.
* `farcaster-checks.json` covers validation against actual per-query truths, per-edit member counts, full final index reconstruction, agreement with the frozen initial/final roots and input digest, byte-for-byte **length** and round checks against each of the eight previously measured 4 KiB arms on every read, plus a digest check of deterministic counters for all methods across three repetitions.
