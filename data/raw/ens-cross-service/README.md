# ENS supplemental workload

The service state is a derived registration-history index. For a given Ethereum wallet, the answer is the full label hash of the most recent .eth registration awarded to that wallet by the covered registrar controllers. The ENS contract's NameRegistered event indexes both the label hash and recipient address. Each new award to that wallet updates the historical answer. Ownership transfers, renewals, expiries and changing a primary name are separate questions. See the [ENS controller event](https://github.com/ensdomains/ens-contracts/blob/master/contracts/ethregistrar/ETHRegistrarController.sol) and the [Gskril dataset release](https://github.com/gskril/ens-data/releases/tag/snapshot-2026-10-26).

[protocol.md](protocol.md) freezes the projection, window and simulated client before extraction and benchmarking. [manifest.json](manifest.json) reports all nine realized schedules. [registration-events.tsv](registration-events.tsv) preserves the actual within-block log order of all selected awards. The release audit CSV confirms the block, log index, transaction and label of all 6,798 registrations in the window against the raw logs. The earliest and latest observed registrations occurred at 2023-09-11 02:02:35 and 2023-09-18 02:52:23 UTC.

A fixed 1/16 sample selected by a separate SHA-256 hash begins with 43,780 distinct wallet keys and ends with 43,994. It has 461 registration events in 427 blocks. Each simulated read addresses one wallet from the initial population. Thus the request model does not test negative lookups, reads to new wallets, or the observed client mix. Across the nine schedules there is no case where a queried wallet's own value changes between two visits. This makes the workload informative about changes elsewhere in a shared index. Eight reads in seed 303 at the high switching rate touch a wallet that already had an event in the observation window.

The replay TSV has 20-byte wallet keys, 32-byte unsigned big-endian label hashes represented in lossless decimal, and a 16-bit page slot at offset 18. Prepared answer sequences were independently re-read against the chronological write file. The observed switch counts across the three seeds were 201–211, 1,000–1,014 and 1,839–1,849 respectively, each out of 2,048 reads. First reads are labelled separately.

Rebuild from the repository root with the installed local archive:

```sh
uv run --no-project --with pyarrow --with pycryptodome python data/raw/ens-cross-service/generate.py
```
