# ACRIMP Reproducibility and Artifact Evaluation Guide

**English** · [简体中文](REPRODUCIBILITY.zh-CN.md) · [Repository Overview](../README.md)

> **Manuscript version.** Table, figure and section numbers follow the manuscript and supplement dated 2026-12-29, under review at IEEE Transactions on Cloud Computing (single-blind). They cover Tables 1–4, Figs. 1–6, supplementary Tables S-I to S-VIII and Sections S-1 to S-3. Numbering may change in later versions.

> **Links that do not open on GitHub.** The raw archives are not in Git. The dataset notes under `data/raw/` contain 104 links to those files, and they return 404 on the GitHub website. They work locally after you [restore or rebuild the inputs](#restoring-files-that-are-not-in-git).

This guide maps the reported ACRIMP results to their ledgers and code. It covers offline verification, public data acquisition, experiment replays, and rebuilding the standalone diagrams.

---

## 1. Environment and Toolchain Requirements

### Core Python Environment (Required for All Tiers)

The core prototype, unit tests, offline ledger audits, and Python-based experiments require Python 3.14 (or compatible Python 3.12+) and the packages pinned in [`requirements.txt`](../requirements.txt):

```sh
git clone https://github.com/juanbufu/ACRIMP.git
cd ACRIMP
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Set `PYTHONPATH=.` and `PYTHONHASHSEED=0` when invoking experiment scripts directly from the repository root.

### Optional toolchains for external baselines and figures

| Component / Experiment | Required Toolchain | Reference Directory |
|---|---|---|
| Native JMT baseline | Rust (`cargo` 1.93.0+ / compatible) with pinned `jmt 0.12.0` | [`screening/native_jmt/`](../screening/native_jmt/README.md) |
| Native IAVL / ICS-23 baseline | Go (`go` 1.25.6 or later) with pinned `iavl v1.3.6` & `ics23 v0.10.0` | [`screening/native_iavl/`](../screening/native_iavl/README.md) |
| Native Authentikit (CCS 2025) baseline | OCaml (`ocamlopt` 5.5+ / 4.14.2+) compiling `veri-auth` commit `24c41ec37e5f12f75a40b00c65b787dea63810b0` | [`results/authentikit/native/`](../results/authentikit/native/INTERFACE.md) |
| Hexary MPT baseline | Python 3.13 + `trie==3.1.0` | [`results/month-mpt/requirements-mpt.txt`](../results/month-mpt/requirements-mpt.txt) |
| Uniswap V2 pool-reserve swaps (Suppl. S-3.3) | `duckdb==2.0.0` + `numpy` (e.g., via `uv run --with duckdb==2.0.0`) | [`results/uniswap-v2-swaps/replay.py`](../results/uniswap-v2-swaps/replay.py) |
| Raw on-chain trace collectors (Ethereum / Optimism) | `eth-abi` + `eth-hash[pycryptodome]` (plus `pyarrow` for ENS) | [`data/raw/`](../data/raw) |
| Standalone figures | TeX Live with `latexmk`, `standalone`, TikZ and PGFPlots | [Figure sources](figures/source) |

### Tested platform and expected run time

| Item | Recorded setup |
|---|---|
| Machine | Apple M5 (arm64), 10 CPU cores, 16 GB RAM, macOS 27; no GPU needed |
| Other platforms | Not tested. The JMT cache ledger uses macOS `malloc_size`, so that baseline needs macOS as written |
| Languages | Python 3.14.3, Rust 1.93.0, Go 1.25.6 (declared in `go.mod`), OCaml 5.5.2, uv 0.9.28 |
| Figures | TeX Live 2026, pdfTeX 1.40.29, latexmk 4.87 |
| Disk | About 0.4 GB for the checkout and Python environment. Restoring the evidence adds a 1.0 GB archive and 1.2 GB of extracted files. The eight upstream ENS archives add 4.4 GB |

| Step | Time on this machine |
|---|---|
| `make test` | About 1 s |
| `make audit` | About 7 s |
| `make figures` | About 3 s |
| Core replay, seven methods, daily resets, one repetition | About 1 min, 0.55 GB peak memory |
| Core replay, all four reset periods, three repetitions | About 12 min, estimated from the row above |
| Other baselines and public data collection | Not timed end to end. Collection depends on endpoint limits |

Traffic bytes, roots and answer digests are deterministic and should match exactly. CPU times depend on the machine and its load. Paired CPU differences between close methods cross zero even on the recorded machine, for example −0.19 to +0.30 s against cached compact multiproofs, so compare their direction and range instead of expecting the same seconds.

---

## 2. Offline verification

A clean checkout supports the unit tests and ledger audits. Four schedule integration tests require `data/raw/farcaster-daily/initial.json.gz` and `trace.jsonl.gz` and are skipped when either input is missing. See the [daily trace guide](../data/raw/farcaster-daily/trace-README.md) to prepare those inputs.

```sh
# 1. Run the test suite
make test

# 2. Verify 30-day Farcaster aligned ledgers (0/1/3/7-day resets), fault-recovery runs,
#    server-resource ledgers, and Authentikit paired summaries
make audit

# 3. Rebuild transition and same-address repeat packet-shape tables (Suppl. Table S-III)
.venv/bin/python results/repeat-wire/summarize.py

# 4. Rebuild signature-service selection ablation ledger from archived per-query CSVs (Table 4)
.venv/bin/python results/cache-lifetime/service.py
```

### Restoring files that are not in Git

The evidence manifest lists 2,772 files in `evidence.tar.gz` (1.2 GB extracted) and eight upstream ENS archives (4.4 GB). There are two ways to obtain them:

1. **Rebuild** the inputs from public sources with the commands in Section 3. Upstream archive URLs are in the `upstream_url` column of the [manifest](archive/EVIDENCE_MANIFEST.csv).
2. **Unpack** `evidence.tar.gz`. It has no public download address yet, so ask the authors for a copy. Its SHA-256 must be `55c98b732a938738beb3487b0fbfd18c987d257c7bfafdaa0755f8f72dc64ee7`, as recorded in [`archive/PACKAGING.json`](archive/PACKAGING.json). Unpack it at the repository root so that files return to their original paths:

```sh
shasum -a 256 work/downloads/evidence.tar.gz
tar -xzf work/downloads/evidence.tar.gz
```

Check the extracted files against the manifest:

```sh
.venv/bin/python - <<'PY'
import csv, hashlib
from pathlib import Path
rows = [r for r in csv.DictReader(open("docs/archive/EVIDENCE_MANIFEST.csv")) if r["storage"] == "evidence.tar.gz"]
bad = [r["path"] for r in rows if not Path(r["path"]).is_file()
       or hashlib.sha256(Path(r["path"]).read_bytes()).hexdigest() != r["sha256"]]
print(len(rows), "files listed,", len(bad), "missing or different")
print("\n".join(bad[:20]))
PY
```

The manifest rows marked `git` record the source snapshot used to create the bundle. The hash of `data/raw/mixed-access/social/replay.py` predates the package rename to `acrimp` and does not match the current file.

For a full test run, `data/raw/farcaster-daily/initial.json.gz` and `trace.jsonl.gz` must both be present. `make test` should then report 141 tests with none skipped. Without them, the four schedule tests are skipped.

### Known source-hash mismatches

Three frozen hash lists cover 25 entries. Seventeen match and eight fail, across six files. The commands below are therefore expected to report `FAILED` for the listed entries and exit with an error:

```sh
shasum -a 256 -c results/fresh72/controls-freeze.sha256
shasum -a 256 -c results/fresh72/frozen-sources.sha256
shasum -a 256 -c results/independent-confirmation/policies.sha256
```

| File | Lists | Current SHA-256 | Frozen SHA-256 |
|---|---|---|---|
| `screening/binding_workloads/adaptive_fused.py` | C, F, P | `f8edfe8d84027dac274c862f49f727de405cf93550550bc16311d48560a1f148` | `489c732eb83e669a197b7381a4314bf5b05058de0d76befb51b777e6ac317fc8` |
| `screening/binding_workloads/hybrid_engine.py` | F | `2eabc8a508a3e855a262d85332bee9368475d5dd3df83cd2a60026de3f35f37b` | `e1efac9caed36f01d8eb8a45f2400c54b2aac1c436c109956e8592457136df38` |
| `screening/binding_workloads/policies.py` | P | `43f9a0fddc0d65ac37e449063ce25383bbdb5a45f4feccb642361e7ca41ef031` | `5d0ec71bdebc01e92800d8c2ca6a4965d1e1db1ef2cb1a7cb196bc66843ccc52` |
| `screening/binding_workloads/rival.py` | P | `820f8c370dea500a1dff3f03563eae215a8f508b019f3526d3aed648d1fef09d` | `777298892d8fec83b25058fb9606d8efd9169dbfb46b8eeefad240dde81efbe1` |
| `screening/daily_binding/auth.py` | P | `4fd3b49dc823333474de50138749e802f3eb383b03b803855ad2d65c06002f4a` | `874763eed4f75d7ec7423b8f465b92561f69413b96ba974285dcf2d9b43e67f8` |
| `screening/daily_binding/replay.py` | P | `cbef2631a922521d489acdbcd1b1e6eebe9679a83b634419cced96efb18393ac` | `42b20880d804714101b05ef380d72689a5ce95c754dce97e9cbd13894c722ef8` |

C = `results/fresh72/controls-freeze.sha256`, F = `results/fresh72/frozen-sources.sha256`, P = `results/independent-confirmation/policies.sha256`.

The mismatch dates from the first import into Git or earlier. The frozen versions of these six files have not been found, so the cause is unknown. **We do not claim that the current code is byte-identical to the code that produced these two result sets.** The lists are kept unchanged.

- **Affected:** the pre-freeze statements for the 72-hour walkthrough-window controls (`results/fresh72/`) and the USDC confirmation (`results/independent-confirmation/`). Other replays import some of the same modules, but these lists do not describe them.
- **Checked on 2026-12-29:** we reran repetition 0 of both USDC splits, the 72-hour controls and the 72-hour routed replay with the current code. Request and reply bytes, cache peaks and roots all matched the stored ledgers, including per-query bytes where stored. Only timing columns differed. This supports the traffic numbers but does not recover the frozen source or its CPU timings.

See Section 3 to reconstruct inputs from public blockchain archives.

---

## 3. Public Data Sources and Input Reconstruction (No Large Raw Files in Git)

Raw blockchain traces and multi-GB archives are **not** stored in Git. Instead, every dataset is reconstructed from public endpoints, open block-explorer/portal APIs, or pinned GitHub/AWS releases with cryptographic hash verification recorded in [`archive/EVIDENCE_MANIFEST.csv`](archive/EVIDENCE_MANIFEST.csv).

| Dataset / Workload | Chain & Contract / Archive | Exact Range & Scale | Public Upstream Sources | Local Collector / Export Entry Points |
|---|---|---|---|---|
| **Farcaster 30-day** (Tables 3–4, Fig. 6, Suppl. Tables S-II–S-VI) | Optimism `IdRegistry` (`0x00000000fc6c5f01fc30151999387bb99a9f489b`) | Blocks `[112,034,650, 113,330,650)` (2023-11-11 to 2023-12-11 UTC); 66,513 reads (33,784 sig-service), 15,290 write groups | [SQD Optimism Portal](https://portal.sqd.dev/datasets/optimism-mainnet/stream) · [Optimism RPC](https://mainnet.optimism.io) · [IdRegistry.sol](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/IdRegistry.sol) | [`data/raw/farcaster-full/`](../data/raw/farcaster-full/README.md) · [`data/raw/farcaster-full-reads/`](../data/raw/farcaster-full-reads/README.md) · [`results/cache-lifetime/data-export.py`](../results/cache-lifetime/data-export.py) |
| **Farcaster 72-h windows** (32-MiB sweep in Table S-V(B), Walkthrough Fig. 3, held-out service in Sec. 7.2) | Optimism `IdRegistry` & `SignedKeyRequestValidator` | Capacity sweep `[115,922,650, 116,052,250)` (60,634 reads); walkthrough window `[116,052,250, 116,181,850)` (36,531 reads); held-out service window `[116,181,850, 116,311,450)` (30,635 / 15,150 reads) | Same Optimism sources + [SignedKeyRequestValidator.sol](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/validators/SignedKeyRequestValidator.sol#L82-L110) | [`data/raw/farcaster-pickle-holdout/`](../data/raw/farcaster-pickle-holdout/README.md) · [`data/raw/farcaster-next72h/`](../data/raw/farcaster-next72h/README.md) · [`data/raw/farcaster-caller-confirm72h/`](../data/raw/farcaster-caller-confirm72h/README.md) |
| **USDC Disperse (92-day Q4 & 3-day)** (Suppl. Table S-VII(A)) | Ethereum `Disperse` & `FiatTokenV1` (USDC) | Q4 2025 blocks `[23,479,244, 24,136,052]` (20,354 checks, 126 admin write groups); Jan 1–3, 2026 (576 checks) | [Disperse.sol](https://github.com/banteg/disperse/blob/15fa895bf05478a95f8fe1af11746fae2551292e/brownie-disperse/contracts/Disperse.sol) · [FiatTokenV1.sol](https://github.com/circlefin/stablecoin-evm/blob/v2.2.0/contracts/v1/FiatTokenV1.sol) · SQD / PublicNode RPC | [`data/raw/independent-confirmation/`](../data/raw/independent-confirmation/README.md) · [`data/raw/disperse-cross-service/`](../data/raw/disperse-cross-service/README.md) |
| **UBI / Proof of Humanity v1** (Sec. 7.3 & Suppl. S-3.1 negative control) | Ethereum `UBI` & `ProofOfHumanity` | Blocks `[13,400,000, 13,600,000)` (extended window 6,942 reads over 6,252 wallets, 503 mutating txs) | [UBI.sol](https://github.com/DemocracyEarth/ubi/blob/master/contracts/UBI.sol) · [ProofOfHumanity.sol](https://github.com/Proof-Of-Humanity/Proof-Of-Humanity/blob/master/contracts/ProofOfHumanity.sol) · [SQD Ethereum](https://sqd.dev/chains/ethereum/) · [CryptoHouse](https://crypto.clickhouse.com/) | [`data/raw/cross-service-identity/`](../data/raw/cross-service-identity/README.md) |
| **ENS Resolver, Wallet, & Expiry** (Suppl. Table S-VII(B) & boundaries) | Ethereum ENS public resolvers & `.eth` registrar | 2023-08-28–09-04 (5,838 resolver writes); blocks `[18,060,000, 18,110,000)` (14,902 expiry writes); 512 / 2,048 synthetic reads | [`gskril/ens-data` (`snapshot-2026-10-26`)](https://github.com/gskril/ens-data/releases/tag/snapshot-2026-10-26) · [`pragseclab/ens-dropcatching`](https://github.com/pragseclab/ens-dropcatching/tree/b852c1ff9b754724b37735e2769f4e03f59e074f) · [SQD Ethereum](https://sqd.dev/chains/ethereum/) · [CryptoHouse](https://crypto.clickhouse.com/) · [AWS ETH](https://github.com/aws-solutions-library-samples/guidance-for-digital-assets-on-aws/blob/main/analytics/README.md) | [`data/raw/ens-pilot/`](../data/raw/ens-pilot/protocol.md) · [`data/raw/ens-cross-service/`](../data/raw/ens-cross-service/README.md) · [`results/ens-controlled/dataset.md`](../results/ens-controlled/dataset.md) |
| **Uniswap V2 Router02** (Suppl. S-3.2) | Ethereum `UniswapV2Router02` & `Factory` | Blocks `[11,000,000, 11,010,000)` (9,127 `getPair` calls, 322 creations) | [SQD Ethereum](https://sqd.dev/chains/ethereum/) & Ethereum RPC | [`results/uniswap-v2-router02/collect.py`](../results/uniswap-v2-router02/collect.py) |
| **Uniswap V2 Pool-Reserve Swaps** (Suppl. S-3.3, Table S-VIII) | Ethereum `UniswapV2Pair` cohort (2025-06-01 UTC) | 326 newly created pools, 44,065 strict reads (44,353 sensitivity), 45,600 updates | [AWS Public Blockchain Parquet (`2025-06-01`)](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2025-06-01/part-00000-b650fcbd-aaea-4b65-bc44-bcf4e43cd597-c000.snappy.parquet) (SHA-256 `e15e2a38...`) · [UniswapV2Pair.sol](https://github.com/Uniswap/v2-core/blob/master/contracts/UniswapV2Pair.sol) | [`results/uniswap-v2-swaps/replay.py`](../results/uniswap-v2-swaps/replay.py) |

### Example Input Acquisition & Normalization Commands

**Farcaster 30-day normalized trace (`work/cache-lifetime/inputs.tsv`):**

```sh
# 1. Collect & decode Optimism IdRegistry events (requires public OP RPC / SQD access)
.venv/bin/python data/raw/farcaster-full/collect.py
.venv/bin/python data/raw/farcaster-full/decode.py --verify --batch 600 --workers 7
.venv/bin/python data/raw/farcaster-full/crosscheck.py

# 2. Collect & decode Optimism execution frames
.venv/bin/python data/raw/farcaster-full-reads/long_calls.py
.venv/bin/python data/raw/farcaster-full-reads/decode_long.py --verify

# 3. Export canonical 30-day replay input (verified against results/cache-lifetime/data-manifest.json)
.venv/bin/python results/cache-lifetime/data-export.py
```

**Farcaster 72-hour windows (capacity sweep, walkthrough, held-out service):**

```sh
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_writes.py
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py capture
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py decode

.venv/bin/python data/raw/farcaster-next72h/collect_writes.py
.venv/bin/python data/raw/farcaster-next72h/collect_reads.py capture
.venv/bin/python data/raw/farcaster-next72h/collect_reads.py decode
.venv/bin/python data/raw/farcaster-next72h/export_inputs.py

.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_reads.py capture
.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_writes.py
.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_reads.py decode
.venv/bin/python data/raw/farcaster-caller-confirm72h/export_inputs.py
```

**USDC Disperse (Q4 2025) & UBI (Proof of Humanity v1):**

```sh
# USDC Disperse Q4 2025 (offline rebuild from archived chain logs in data/raw/independent-confirmation/)
.venv/bin/python -m screening.binding_workloads.independent_source

# UBI Proof of Humanity v1 (run sequentially from data/raw/cross-service-identity/)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python acquire.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python enumerate_ch.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python enumerate.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python export.py)
```

---

## 4. Paper & Supplement Claim-to-Artifact Matrix

The table uses manuscript and supplement numbering to identify each result and its corresponding artifacts.

Run every command from the repository root after this setup:

```sh
export PYTHONPATH=. PYTHONHASHSEED=0
```

Each command in a cell is separate and can be copied on its own. Replays need the inputs described in Section 3.

| Paper / Suppl. Artifact | Description | Primary Tracked Ledgers | Reproduction Driver / Command |
|---|---|---|---|
| **Tables 1–2, Table S-I** | Protocol comparison, workload summary, comparator identities | [Data sources](#3-public-data-sources-and-input-reconstruction-no-large-raw-files-in-git) · [Baseline provenance](#6-baseline-provenance-and-identifier-mapping) | Descriptive, no replay |
| **Suppl. Sec. S-1.1** | Snapshot synchronizer sizing | [`hybrid_engine.py`](../screening/binding_workloads/hybrid_engine.py) | Describes the protocol, no replay |
| **Fig. 1** | Directory hierarchy and verification path | [`fig-index-path.tex`](figures/source/fig-index-path.tex) (schematic, no data input) | `make figures`<br>output: `work/figures/fig-index-path.pdf` |
| **Fig. 2** | Three-party architecture and trust boundary | [`fig-architecture.tex`](figures/source/fig-architecture.tex) (schematic, no data input) | `make figures`<br>output: `work/figures/fig-architecture.pdf` |
| **Fig. 4** | Selection and reconstruction pipeline | [`fig-pipeline.tex`](figures/source/fig-pipeline.tex) (schematic, no data input) | `make figures`<br>output: `work/figures/fig-pipeline.pdf` |
| **Fig. 5** | End-to-end verification logic | [`fig-verification-paths.tex`](figures/source/fig-verification-paths.tex) (schematic, no data input) | `make figures`<br>output: `work/figures/fig-verification-paths.pdf` |
| **Fig. 3** (Sec. 4.1) | Measured two-query walkthrough (#3,630 & #3,636) | [`results/farcaster-pair/wire.csv`](../results/farcaster-pair/wire.csv) · [`wire.json`](../results/farcaster-pair/wire.json) · [`fig-walkthrough.tex`](figures/source/fig-walkthrough.tex) | `.venv/bin/python results/farcaster-pair/replay.py` |
| **Table 3 & Fig. 6(a)** (Sec. 7.1) | 30-day Farcaster: ACRIMP vs. compact, PICKLE, Miller, JMT, selection controls | [`results/cache-lifetime/analysis-comparison.csv`](../results/cache-lifetime/analysis-comparison.csv) · [`analysis-pairs.csv`](../results/cache-lifetime/analysis-pairs.csv) | `.venv/bin/python results/cache-lifetime/replay.py --rep 0`<br>`.venv/bin/python results/cache-lifetime/replay.py --rep 1`<br>`.venv/bin/python results/cache-lifetime/replay.py --rep 2`<br>`.venv/bin/python results/cache-lifetime/replay_checks.py` |
| **Fig. 6** (Sec. 7.1) | Quantitative overview, panels (a) and (b) | [`fig-empirical-overview.tex`](figures/source/fig-empirical-overview.tex) · [per-query ledgers](../results/cache-lifetime/outputs) | See [refreshing Fig. 6](#refreshing-fig-6) |
| **Table 3 & Table S-II** | Authentikit (CCS 2025) specialized & generic OCaml baselines | [`results/authentikit/summary.csv`](../results/authentikit/summary.csv) · [`paired-runs.csv`](../results/authentikit/paired-runs.csv) | `(cd results/authentikit/native && python3 build.py && python3 check.py)`<br>`python3 results/authentikit/replay.py --rep 1 2 3`<br>`python3 results/authentikit/analysis.py` |
| **Table 3 & Table S-II** | Native Go IAVL / ICS-23 baseline | [`results/native-iavl/summary.json`](../results/native-iavl/summary.json) · [`answer-mix.csv`](../results/native-iavl/answer-mix.csv) | `.venv/bin/python results/native-iavl/run.py`<br>`.venv/bin/python results/native-iavl/answer-mix.py` |
| **Table 3 & Table S-II** | Cached Hexary MPT baseline (`py-trie 3.1.0`, Python 3.13) | [`results/month-mpt/summary.json`](../results/month-mpt/summary.json) · [`runs.csv`](../results/month-mpt/runs.csv) | `work/rival-mpt-venv/bin/python results/month-mpt/run.py`<br>`work/rival-mpt-venv/bin/python results/month-mpt/check.py` |
| **Table 3** | Native Rust JMT (`jmt 0.12.0`) baseline | [`results/cache-lifetime/jmt-summary.csv`](../results/cache-lifetime/jmt-summary.csv) · [`jmt-runs.csv`](../results/cache-lifetime/jmt-runs.csv) | `.venv/bin/python results/cache-lifetime/jmt-run.py` |
| **Table 3** | Kim verified-ancestor port & paired descendant test | [`results/kim-ancestor/summary.csv`](../results/kim-ancestor/summary.csv) · [`diagnostics.csv`](../results/kim-ancestor/diagnostics.csv) | `.venv/bin/python results/kim-ancestor/freeze.py`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 0`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 1`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 2`<br>`.venv/bin/python results/kim-ancestor/summarize.py`<br>`.venv/bin/python results/kim-ancestor/diagnose.py` |
| **Table 3 & Table S-V(A)** | $V^2$FS page cache, ordinary point proofs, depth $\le 1/\le 2$ controls | [`results/system-factors/extended-comparison.csv`](../results/system-factors/extended-comparison.csv) | `.venv/bin/python results/system-factors/extended.py 0`<br>`.venv/bin/python results/system-factors/extended.py 1`<br>`.venv/bin/python results/system-factors/extended.py 2`<br>`.venv/bin/python results/system-factors/extended_summary.py` |
| **Table S-III** | Full-month Farcaster transition & repeat-wire breakdown | [`results/repeat-wire/scopes.csv`](../results/repeat-wire/scopes.csv) · [`repeat-shapes.csv`](../results/repeat-wire/repeat-shapes.csv) | `.venv/bin/python results/repeat-wire/summarize.py`<br>`.venv/bin/python results/repeat-wire/capture.py` |
| **Table 4, Fig. 6(b), Table S-IV** | Selection-only ablation in signature service & caller-group raw bytes | [`results/cache-lifetime/service.csv`](../results/cache-lifetime/service.csv) · [`service-mechanism-summary.json`](../results/cache-lifetime/service-mechanism-summary.json) | `.venv/bin/python results/cache-lifetime/service.py`<br>`.venv/bin/python results/cache-lifetime/figure6_data.py`<br>`.venv/bin/python -B results/cache-lifetime/service-mechanism-replay.py` |
| **Table S-V(A)** | Node reuse age ledger & per-query cold-clear tie (`48,331,142 B`) | [`results/cache-lifetime/reuse-age.csv`](../results/cache-lifetime/reuse-age.csv) · [`cold-control.json`](../results/cache-lifetime/cold-control.json) | `.venv/bin/python results/cache-lifetime/reuse_age.py`<br>`.venv/bin/python results/cache-lifetime/cold-control.py` |
| **Table S-VI** | Write-interval stratification on daily address switches | [`results/system-factors/activity.csv`](../results/system-factors/activity.csv) | `.venv/bin/python results/system-factors/activity.py`<br>`.venv/bin/python results/system-factors/activity_report.py` |
| **Table S-V(B)** | Capacity sweep (256 KiB–4 MiB) & controlled 1 Mbit/s TCP latency | [`results/system-factors/capacity-summary.csv`](../results/system-factors/capacity-summary.csv) · [`network-paired.csv`](../results/system-factors/network-paired.csv) | `.venv/bin/python results/system-factors/capacity-run.py python 0`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 0`<br>`.venv/bin/python results/system-factors/capacity-run.py python 1`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 1`<br>`.venv/bin/python results/system-factors/capacity-run.py python 2`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 2`<br>`.venv/bin/python results/system-factors/capacity-summary.py`<br>`.venv/bin/python results/system-factors/network-run.py`<br>`.venv/bin/python results/system-factors/network-report.py` |
| **Sec. 7.2 & Table S-V(B)** | 72-h Farcaster sweep up to 32 MiB (`36.96%` below JMT; 0/25 switches) | [`results/cache-curve/curve.csv`](../results/cache-curve/curve.csv) · [`results/native-jmt/cache-budget.md`](../results/native-jmt/cache-budget.md) | See [rebuilding the 32 MiB sweep](#rebuilding-the-32-mib-sweep) |
| **Table S-V(C)** | Fault recovery (66 & 663 faults) & server memory/CPU profiling | [`results/session-recovery/comparison.csv`](../results/session-recovery/comparison.csv) · [`results/session-resources/memory-summary.csv`](../results/session-resources/memory-summary.csv) | `.venv/bin/python results/session-recovery/replay.py`<br>`.venv/bin/python results/session-recovery/summarize.py`<br>[Section 5.3](#53-sensitivity-tcp-replay-fault-recovery-and-server-resources)<br>`.venv/bin/python results/session-audit/verify.py` |
| **Table S-VII(A)** | USDC Disperse shared vs. per-payer (routed compact, immediate sync, PICKLE) | [`results/hybrid-4k/smallpage-cached-summary.csv`](../results/hybrid-4k/smallpage-cached-summary.csv) · [`results/compact-audit/system.csv`](../results/compact-audit/system.csv) | `.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 0 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 1 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 2 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary --cached`<br>`.venv/bin/python -m screening.binding_workloads.compact_router caller`<br>`.venv/bin/python -m screening.binding_workloads.compact_router payer` |
| **Table S-VII(B)** | Controlled ENS name-to-address resolver (5 revisit rates $\times$ 5 seeds) | [`results/ens-controlled/method-summary.csv`](../results/ens-controlled/method-summary.csv) · [`paired-gaps.csv`](../results/ens-controlled/paired-gaps.csv) | `.venv/bin/python -m screening.binding_workloads.ens_controlled_trace`<br>`.venv/bin/python -m screening.binding_workloads.ens_controlled_bench`<br>`.venv/bin/python -m screening.binding_workloads.ens_controlled_figures` |
| **Sec. 7.2 (held-out), Sec. 7.3 & Suppl. S-3.1** | Held-out 72-h Farcaster (Sec. 7.2, 714 first reuses); UBI negative control, Q4 USDC local, 3-day USDC (Sec. 7.3 & Suppl. S-3.1) | [`results/cross-service/bench-ubi-ext-summary.csv`](../results/cross-service/bench-ubi-ext-summary.csv) · [`real-service-table.md`](../results/cross-service/real-service-table.md) | [Section 5.4](#54-cross-workload-suites-usdc-ens-ubi-held-out-farcaster-uniswap-v2) |
| **Suppl. Sec. S-3.2** | Pre-specified Uniswap V2 Router02 validation (`9,127` lookups) | [`results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv`](../results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv) | `uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/collect.py`<br>`uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/build_input.py`<br>`uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/crosscheck.py`<br>`.venv/bin/python results/uniswap-v2-router02/replay.py` |
| **Suppl. Sec. S-3.3 & Table S-VIII** | Uniswap V2 pool-reserve swaps (`44,065` strict reads) | [`results/uniswap-v2-swaps/result.json`](../results/uniswap-v2-swaps/result.json) | `uv run --no-project --with duckdb==2.0.0 --with numpy python -B results/uniswap-v2-swaps/replay.py work/real-chain/day.logs.parquet` |

#### Rebuilding the 32 MiB sweep

`cache_curve_figures` only collects and plots existing ledgers. The commands below produce those ledgers first. They overwrite tracked files, so run them in a copy of the repository. The expected 72-hour Farcaster totals at 32 MiB are 19,475,433 B for ACRIMP and 30,893,367 B for JMT.

```sh
# Inputs and the native binary
export PYTHONPATH=. PYTHONHASHSEED=0 CARGO_TARGET_DIR=/tmp/acrimp-jmt-target
cargo build --release --locked --manifest-path screening/native_jmt/Cargo.toml
.venv/bin/python -m screening.binding_workloads.native_jmt_inputs

# ACRIMP, one replay per budget (KiB); 32768 is the 32 MiB point
for budget in 384 512 1024 4096 32768; do
  for workload in farcaster caller payer; do
    .venv/bin/python -m screening.binding_workloads.native_jmt_proofcache "$workload" "$budget" 0 "results/native-jmt/ours-$workload-$budget-0.json"
  done
done

# JMT at 64, 128, 256, 512 KiB and 1, 4, 32 MiB; writes results/native-jmt/raw-runs.csv
.venv/bin/python screening/native_jmt/replay.py /tmp/acrimp-jmt-target/release/proofcache-native-jmt

# JMT at 384 KiB; each call prints one CSV record for results/native-jmt/jmt-384.csv
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-farcaster.tsv farcaster caller cache 393216
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-usdc.tsv usdc caller cache 393216
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-usdc.tsv usdc payer cache 393216

# Paired 1 MiB timings and the other methods at every budget
.venv/bin/python -m screening.binding_workloads.native_jmt_paired /tmp/acrimp-jmt-target/release/proofcache-native-jmt
for rep in 0 1 2; do
  for workload in farcaster usdc-caller usdc-payer; do
    .venv/bin/python -m screening.binding_workloads.cache_curve_controls "$workload" --rep "$rep"
  done
done
.venv/bin/python -m screening.binding_workloads.cache_curve_controls summary

# Collect the ledgers above into results/cache-curve/curve.csv and draw the plots
.venv/bin/python -m screening.binding_workloads.cache_curve_figures
```

---

## 5. Step-by-Step Experiment Execution Commands

All commands below run from the repository root (`ACRIMP/`).

### 5.1 Core 30-Day Farcaster Replay & Selection Ablations

Ensure `work/cache-lifetime/inputs.tsv` has been generated via `results/cache-lifetime/data-export.py` (or unpacked from an evidence bundle). Move aside existing `results/cache-lifetime/outputs/` if you wish to measure fresh timings rather than skipping completed rounds:

```sh
export PYTHONPATH=.
export PYTHONHASHSEED=0

# Main 7-arm replay (ACRIMP, compact-deep, compact-leaf, compact-frontier, PICKLE, Miller, routed compact)
.venv/bin/python results/cache-lifetime/replay.py --rep 0
.venv/bin/python results/cache-lifetime/replay.py --rep 1
.venv/bin/python results/cache-lifetime/replay.py --rep 2
.venv/bin/python results/cache-lifetime/replay_checks.py

# Signature-service ablation, node reuse age, per-query cold reset, and wire attribution
.venv/bin/python results/cache-lifetime/service.py
.venv/bin/python results/cache-lifetime/reuse_age.py
.venv/bin/python results/cache-lifetime/cold-control.py
.venv/bin/python -B results/cache-lifetime/service-mechanism-replay.py
.venv/bin/python results/cache-lifetime/verify.py

# Two-query walkthrough (#3,630 / #3,636) and repeat-wire dissection
.venv/bin/python results/farcaster-pair/replay.py
.venv/bin/python results/repeat-wire/summarize.py
.venv/bin/python results/repeat-wire/capture.py
```

### 5.2 External Baselines (Authentikit, Native JMT, Native IAVL, Hexary MPT, Kim)

```sh
# 1. Authentikit (CCS 2025 OCaml native bridge)
(cd results/authentikit/native && python3 build.py && python3 check.py)
PYTHONPATH=. python3 results/authentikit/check_packets.py
PYTHONPATH=. python3 results/authentikit/check_roots.py
PYTHONPATH=. python3 results/authentikit/replay.py --rep 1 2 3
python3 results/authentikit/analysis.py

# 2. Native Rust JMT (jmt 0.12.0)
export CARGO_TARGET_DIR=/tmp/acrimp-jmt-target
cargo test --release --locked --manifest-path screening/native_jmt/Cargo.toml
cargo build --release --locked --manifest-path screening/native_jmt/Cargo.toml
.venv/bin/python results/cache-lifetime/jmt-run.py

# 3. Native Go IAVL v1.3.6 / ICS-23 v0.10.0
.venv/bin/python results/native-iavl/run.py
.venv/bin/python results/native-iavl/answer-mix.py

# 4. Hexary MPT (Python 3.13 + py-trie 3.1.0)
uv venv --python 3.13 work/rival-mpt-venv
uv pip install --python work/rival-mpt-venv/bin/python -r results/month-mpt/requirements-mpt.txt
work/rival-mpt-venv/bin/python results/month-mpt/run.py
work/rival-mpt-venv/bin/python results/month-mpt/check.py

# 5. Kim verified-ancestor port & paired descendant test
PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/kim-ancestor/freeze.py
for rep in 0 1 2; do
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/kim-ancestor/replay.py --rep "$rep"
done
PYTHONPATH=. .venv/bin/python results/kim-ancestor/summarize.py
PYTHONPATH=. .venv/bin/python results/kim-ancestor/diagnose.py
```

### 5.3 Sensitivity, TCP Replay, Fault Recovery, and Server Resources

```sh
# Extended controls (depth <= 1/2, V2FS, ordinary point proofs, capacity/count routing)
for rep in 0 1 2; do
  PYTHONPATH=. .venv/bin/python results/system-factors/extended.py "$rep"
done
.venv/bin/python results/system-factors/extended_summary.py

# Write-interval stratification, cache capacity sweeps, and controlled TCP link replay
.venv/bin/python results/system-factors/activity.py
.venv/bin/python results/system-factors/activity_report.py
for rep in 0 1 2; do
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/system-factors/capacity-run.py python "$rep"
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/system-factors/capacity-run.py jmt "$rep"
done
.venv/bin/python results/system-factors/capacity-summary.py
.venv/bin/python results/system-factors/network-run.py
.venv/bin/python results/system-factors/network-report.py

# Fault recovery & server-side memory/CPU profiling
PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/session-recovery/replay.py
.venv/bin/python results/session-recovery/summarize.py
export PYTHONHASHSEED=0 PYTHONPATH=.
for rep in 0 1 2; do
  if [ "$rep" = 1 ]; then set -- cmp-router proofcache; else set -- proofcache cmp-router; fi
  for arm in "$@"; do .venv/bin/python results/session-resources/replay.py "$arm" "$rep"; done
done
for arm in proofcache cmp-router; do .venv/bin/python results/session-resources/replay.py "$arm" mem; done
.venv/bin/python results/session-resources/summarize.py
.venv/bin/python results/session-audit/verify.py
```

### 5.4 Cross-Workload Suites (USDC, ENS, UBI, Held-Out Farcaster, Uniswap V2)

```sh
# USDC Disperse (4-KiB small-page synchronization & routed compact comparison)
for rep in 0 1 2; do .venv/bin/python -m screening.binding_workloads.smallpage_usdc run "$rep" --cached; done
.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary --cached
.venv/bin/python -m screening.binding_workloads.smallpage_usdc audit-wire
.venv/bin/python -m screening.binding_workloads.compact_router caller
.venv/bin/python -m screening.binding_workloads.compact_router payer

# ENS Controlled Resolver Experiment (5 revisit rates x 5 seeds)
.venv/bin/python -m screening.binding_workloads.ens_controlled_trace
.venv/bin/python -m screening.binding_workloads.ens_controlled_bench
.venv/bin/python -m screening.binding_workloads.ens_controlled_figures

# Cross-service confirmation (UBI, Farcaster held-out 72h, Q4/3-day USDC, ENS wallet)
# VALUE_BYTES=32 for Farcaster/ENS, 1 for UBI/USDC
.venv/bin/python -m screening.binding_workloads.cross_service_confirmation <INPUT.tsv.gz> <EXPERIMENT_NAME> --key-bytes 20 --value-bytes <32|1>
PYTHONPATH=. .venv/bin/python results/cross-service/trace_reuse.py <INPUT.tsv.gz> <EXPERIMENT_NAME>

# Supplementary Uniswap V2 Router02 (blocks [11,000,000, 11,010,000))
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/collect.py
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/build_input.py
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/crosscheck.py
.venv/bin/python results/uniswap-v2-router02/replay.py

# Supplementary Uniswap V2 Pool-Reserve Swaps (after downloading the 2025-06-01 AWS S3 parquet to work/real-chain/day.logs.parquet)
PYTHONPATH=. uv run --no-project --with duckdb==2.0.0 --with numpy python -B results/uniswap-v2-swaps/replay.py work/real-chain/day.logs.parquet
```

---

## 6. Baseline Provenance and Identifier Mapping

Historical ledgers retain internal machine arm names created prior to finalizing the ACRIMP manuscript title:

| Historical Machine Identifier | Paper Terminology | Description |
|---|---|---|
| `proofcache` / `compact-deep` | **ACRIMP** | `proofcache` = full protocol (with optional snapshot router); `compact-deep` = local selection-only arm (router disabled) |
| `compact-leaf` | **Strong simple-leaf** | Matched ablation: identical descent loop, tree, codec, and cache, but reverts to frontier node $u$ unless descent reaches a directory leaf |
| `cmp-router` | **Cached compact multiproof (same controller)** | Compact sibling deduplication enhanced with address, answer, digest, and verified-position caches + shared snapshot controller |
| `compact-frontier` | **Fixed frontier (local)** | Sends original frontier node $u$ without descending into stale side branches |
| `compact-depth1` / `compact-depth2` | **Depth-limited ($\le 1$, $\le 2$)** | Selection capped at 1 or 2 levels below the missing frontier position |

- **Archived modules:** `queryscreen/` holds early screening code used by unit tests and data scripts. It does not reproduce any table or figure in the paper. Some modules under `screening/` and `scripts/archive/` are also historical. The supported entry points are the commands in this guide.
- **Native vs. adapted baselines:** Authentikit runs the authors' OCaml prover/verifier (`veri-auth` commit `24c41ec`); JMT runs Rust `jmt 0.12.0`; IAVL runs Go `iavl v1.3.6` + `ics23 v0.10.0`; Hexary MPT runs `py-trie 3.1.0`. All four retain their native tree formats and verifiers, paired with bounded session transport caches built for this benchmark.
- **Mechanism ports:** PICKLE, Miller et al., $V^2$FS page cache, Kim verified-ancestor, and compact multiproofs adapt the cited papers' reuse/repair mechanisms to the common 4-KiB directory and byte/CPU accounting.

---

## 7. Rebuild the standalone figures

Run `make figures` from the repository root. The six vector PDFs are written to `work/figures/`. PNG previews are in [`docs/figures/`](figures).

### Refreshing Fig. 6

The plotted values are written directly in [`fig-empirical-overview.tex`](figures/source/fig-empirical-overview.tex). After new replays, recompute them from the per-query ledgers:

```sh
.venv/bin/python results/cache-lifetime/figure6_data.py
make figures
pdftoppm -png -r 200 -singlefile work/figures/fig-empirical-overview.pdf docs/figures/fig-empirical-overview
```

The first command prints both panels and stops with an error if the figure source differs. In that case, copy the printed percentages into the coordinates and labels, then run it again.
