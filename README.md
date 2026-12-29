# ACRIMP

**English** · [简体中文](README.zh-CN.md)

Adaptive Cache Reuse for Incremental Merkle Proofs in Verifiable Off-Chain Queries

> **Status:** manuscript under review at IEEE Transactions on Cloud Computing (single-blind). This repository matches the version dated 2026-12-29.
>
> **Raw data:** the multi-gigabyte raw archives are not in Git. The dataset notes under `data/raw/` contain 104 links to those files, and they return 404 on GitHub. The [reproducibility guide](docs/REPRODUCIBILITY.md#restoring-files-that-are-not-in-git) explains how to restore or rebuild them and check their SHA-256.

**Authors** · Xingjian Tian¹ ², Nur Haliza Binti Abdul Wahab², Jiageng Chen³

- ¹ Wenzhou Polytechnic University
- ² Faculty of Computing, Universiti Teknologi Malaysia
- ³ Central China Normal University

ACRIMP reduces the proof traffic needed to verify successive off-chain lookups against an authenticated Merkle root. When a cached side-branch digest becomes stale and exactly one child remains valid, the service descends into the other child. It can stop at an internal node, whose verified digest may be reused by later queries. The verifier checks each reply against the authenticated root before admitting new digests into its cache.

![ACRIMP architecture showing the publisher, query service and verifier](docs/figures/fig-architecture.png)

## Main results

The 30-day Farcaster replay has 66,513 queries, a 1 MiB cache per caller, and daily cache resets. Savings refer to bidirectional application-layer traffic.

| Comparison | Scope | Traffic saved |
| --- | --- | ---: |
| Complete ACRIMP vs. cached compact multiproof with the same snapshot controller | All queries | [2.25%](results/cache-lifetime/analysis-comparison.csv) |
| Internal-node stopping vs. strong leaf-only descent, with the same tree, codec, and cache and snapshot routing disabled | All queries | [0.47%](results/comparison-design/selector.csv) |
| Same stopping-rule comparison | 3,590 signature-service address switches | [8.46%](results/comparison-design/selector.csv) |

The savings depend on workload. On the signature service as a whole, complete ACRIMP sent 1.51% more traffic than cached compact multiproofs ([ACRIMP](results/cache-lifetime/outputs/proofcache-1d-queries.csv.gz) and [compact](results/cache-lifetime/outputs/cmp-router-1d-queries.csv.gz) ledgers). ACRIMP used more traffic than cached compact multiproofs in the [controlled ENS replay](results/ens-controlled/method-summary.csv). Internal-node stopping [tied leaf-only descent](results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv) on the Uniswap V2 Router02 trace.

## Quick start

From the repository root, using Python 3.14:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
make test
make audit
```

The unit tests and ledger audits run offline once dependencies are installed. The schedule integration tests run when the Farcaster daily inputs are available. The [reproducibility guide](docs/REPRODUCIBILITY.md) includes the data sources, commands for full replays, and the mapping from reported results to ledgers and scripts.

## Repository structure

| Path | Contents |
| --- | --- |
| [`screening/binding_workloads/`](screening/binding_workloads) | Proof selection, ordered-page verification, wire codecs, and replay implementations |
| [`acrimp/`](acrimp) | Shared Merkle proof utilities |
| [`queryscreen/`](queryscreen) | Archived early screening code used by some tests and data scripts; not a reproduction entry point |
| [`data/raw/`](data/raw) | Input acquisition scripts and dataset metadata |
| [`results/`](results) | Replay drivers, native baseline adapters, and experimental ledgers |
| [`tests/`](tests) | Unit tests |
| [`docs/`](docs) | Reproduction guides, diagrams, figure sources, and evidence manifests |

## Citation and licensing

```bibtex
@misc{Tian2026ACRIMP,
  title  = {ACRIMP: Adaptive Cache Reuse for Incremental Merkle Proofs in Verifiable Off-Chain Queries},
  author = {Tian, Xingjian and Abdul Wahab, Nur Haliza Binti and Chen, Jiageng},
  year   = {2026},
  note   = {Manuscript under review; reproducibility repository}
}
```

- **Code:** [MIT License](LICENSE).
- **Documentation, figures and derived data:** [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/).
- **Public blockchain records, upstream datasets and third-party baselines:** their original licenses and terms.

Ledgers and native baseline packages keep the earlier project name `proofcache` as a frozen identifier. The guide [maps these names](docs/REPRODUCIBILITY.md#6-baseline-provenance-and-identifier-mapping) to the paper's terms and lists [known source-hash mismatches](docs/REPRODUCIBILITY.md#known-source-hash-mismatches).
