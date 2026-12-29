# Farcaster month: native IAVL + ICS-23 and ACRIMP

ACRIMP is the current name; the pre-measurement protocol records CRIMP, and the stored run identifiers (`proofcache`, `crimp_B`) are unchanged.

This extends the [frozen 30-day Farcaster replay](../cache-lifetime/README.md). The activity is observed contract execution; the proof exchanges, caller caches, authenticated indexes and daily clearing policy are experimental. This is the same monthly window, not a holdout. See the [protocol fixed before measurement](protocol.md) and [native adapter](../../screening/native_iavl/README.md).

From the repository root, use the project Python environment and Go toolchain:

```sh
# Only if the canonical inputs.tsv has not been generated:
.venv/bin/python results/cache-lifetime/data-export.py
.venv/bin/python results/native-iavl/run.py
```

The runner checks the frozen input and answer hashes and executes both methods afresh three times. The first native per-query ledger is retained compressed; all three are verified in full. For ACRIMP, the newly measured wire lengths are checked against its [original daily-reset ledger](../cache-lifetime/outputs/proofcache-1d-queries.csv.gz) and root/answer digest. Results describe this implementation and transport under a trusted publisher of each index's root, not consensus-authenticated chain state. Timed process work is distinct from network time. Native library code, tree topology, language, and serialization differ, so the system gap does not isolate ACRIMP's depth selector.

**Measured outcome.** The three rounds reproduced identical request/reply length sequences, native root series, and oracle answers over 66,513 queries (66,734 key reads; 15,290 write groups). IAVL used 29,245,300 B, ACRIMP 20,932,667 B: 8,312,633 B (28.42% of IAVL) saved. ACRIMP sent 66,785 B more in requests but 8,379,418 B less in replies. IAVL served 17,969 exact-root cached key answers and sent 664,061 references to cached proof operations or sibling digests. Peak accounted per-caller cache was 1,044,480 B for IAVL and 316,947 B for ACRIMP.

Whole-replay process CPU medians were 4.800 s (ACRIMP, Python) and 2.199 s (IAVL, Go). The three paired ACRIMP-minus-IAVL differences were +2.772, +2.601, and +2.528 s; median +2.601 s. Both include in-memory index initialization, ordered updates, session work and proof exchanges at both endpoints; IAVL includes native memory-database version commits, ACRIMP its native index maintenance. Input parsing, diagnostic hashing, oracle checks and CSV output are outside the method timers. The IAVL query timer includes session opening/reset; ACRIMP records that work separately and includes it in the total. The comparisons use totals, not query-only timers. No native Go implementation of ACRIMP was measured. See [all rounds](runs.csv), [machine-readable results](summary.json) and [the per-query native ledger](iavl-queries.csv.gz).

[Answer mix](answer-mix.csv) splits the complete ledgers by query outcome without restarting caches: 51,224 all-present queries and 15,289 queries containing an absence (including 221 mixed two-key reads). ACRIMP saves 25.10% and 32.88% of IAVL bytes in the respective groups. Regenerate with `python3 results/native-iavl/answer-mix.py` after the paired replay.
