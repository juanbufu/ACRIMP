# Farcaster: recovery traffic and the cost of a verifier session

The 30-day replay uses all 66,513 queries and 15,290 update groups in their recorded order. Each caller starts cold, retains up to 1 MiB on the **client**, and resets at the same daily boundaries in both protocols. The query order and updates are historical Farcaster contract executions; cache deployment and faults are experimental. The comparator is the complete **cached compact multiproof with the same snapshot admission rule**. Neither method admits a snapshot on this trace.

For the clean month, the [query groups and two repeat packets](../repeat-wire/README.md) separate same-address repeats from address switches. A repeated lookup in that ledger is not a retransmission caused by failure.

## Does the traffic advantage survive losing one end's state?

Each row is an independent replay of the entire month. Faults occur on every 1,000th or 100th warm query (66 or 663 of 66,353 warm queries), at identical positions in both protocols. The first attempt runs normally. If verification rejects, an address reference cannot be decoded, or a sent reply fails to arrive, both protocols use the same **new** recovery wrapper: discard the session state, send a marked cold request and verify against the same position. We charge the rejected or lost first exchange, the reset marker, any rejection notification, the full retry and subsequent cache warm-up. A successful retry costs one additional logical round trip.

| Fault | Injections | ACRIMP, B | Cached compact, B | Net B saved | Saved vs compact | Extra round trips (each method) |
|---|---:|---:|---:|---:|---:|---:|
| None | 0 | 20,932,667 | 21,415,157 | 482,490 | 2.253% | 0 |
| Client loses cache | 66 | 21,336,823 | 21,745,084 | 408,261 | 1.877% | 66 |
| Server loses mirror | 66 | 21,385,585 | 21,791,415 | 405,830 | 1.862% | 45 |
| Sent reply lost before verification | 66 | 21,336,126 | 21,744,455 | 408,329 | 1.878% | 66 |
| Client loses cache | 663 | 23,273,453 | 23,371,723 | 98,270 | 0.420% | 663 |
| Server loses mirror | 663 | 23,158,096 | 23,252,899 | 94,803 | 0.408% | 413 |
| Sent reply lost before verification | 663 | 23,266,471 | 23,365,394 | 98,923 | 0.423% | 663 |

All 66,513 queries in each run returned the recorded values or absences; no incorrect answer was accepted, no query remained unresolved, and at most one retry was needed. Losing server state sometimes costs no additional round trip: a self-contained request can still be served. Resetting more often also leaves less proof material to reuse **after** the retry. The traffic advantage survives all tested schedules but becomes small in the stress runs. The test does not establish a crossover rate, production fault frequency, real network latency, recovery under repeated failure of the retry, or safety against all attacks.

For example, under 663 client-cache losses, the cold retry requests and replies themselves total **481,088 B** for ACRIMP and **463,084 B** for compact. Yet full-month traffic rises by **2,340,786 B** and **1,956,566 B** over the respective clean runs. Of the **384,220 B** erosion in ACRIMP's clean lead, **18,004 B** is the difference between the retries; **366,216 B** comes from changes to first attempts across the trace, including later queries as caches refill. Neither quantity is a latency measurement.

## How much state and CPU does the server use?

Separate fault-free measurement on the same month. Memory is retained Python object storage at query/update boundaries; it is not an operating-system RSS limit. Session rows summarize the maximum for each of 160 caller-day sessions; the combined rows take a simultaneous maximum and count shared objects once. Peak concurrency was eight sessions. Endpoint timing is process CPU, not elapsed or network time.

| Measure | ACRIMP | Cached compact |
|---|---:|---:|
| Median session peak | 200.42 KiB | 197.22 KiB |
| 95th-percentile session peak | 219.26 KiB | 205.92 KiB |
| Largest single session | 222.72 KiB | 211.28 KiB |
| All live sessions together, peak | 1,618,686 B | 1,589,776 B |
| Whole retained server state, peak (includes shared index) | 90,309,649 B | 90,283,500 B |
| Server CPU, whole month (median of three runs) | 3.549 s | 3.106 s |

Taking the difference **within each timing pair**, ACRIMP used an extra **0.419 s** of server CPU (range +0.222 to +0.443 s); it also used an additional **28,910 B** at the simultaneous session-storage peak. Neither is a measurement of an Internet deployment. No inference about memory under faults or projected concurrency is needed for this result.

[Fault protocol, per-query ledgers and CPU](../session-recovery/README.md) · [Resource measurement and per-session records](../session-resources/README.md) · [Original trace and timing rules](../cache-lifetime/data-window.md). To independently reconcile all measured rows against the original clean query schedule, run `python3 results/session-audit/verify.py` from the repository root.
