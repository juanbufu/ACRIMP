# ACRIMP 完整实验复现与审稿指南

[English](REPRODUCIBILITY.md) · **简体中文** · [仓库中文主页](../README.zh-CN.md)

> **稿件版本。** 表、图和章节编号对应 2026-12-29 版论文与补充材料，稿件正在 IEEE Transactions on Cloud Computing 单盲审稿中（under review）。范围包括表 1–4、图 1–6、补充表 S-I 至 S-VIII 和补充 S-1 至 S-3 节。后续版本的编号可能变化。

> **GitHub 网页上打不开的链接。** 原始归档未提交到 Git。`data/raw/` 下的数据集说明有 104 条链接指向这些文件，在 GitHub 网页上点击会显示 404。[恢复或重建输入](#恢复未入-git-的文件)后，可在本地打开。

本指南提供离线核验、公开数据获取、实验回放和独立插图编译的方法，并列出主要结果对应的账本与代码。

---

## 1. 运行环境与工具链准备

### 核心 Python 环境（所有环节必备）

核心算法原型、全部单元测试、离线账本核对以及 Python 主回放实验已在 Python 3.14（兼容 Python 3.12+）与 [`requirements.txt`](../requirements.txt) 下验证：

```sh
git clone https://github.com/juanbufu/ACRIMP.git
cd ACRIMP
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

在仓库根目录直接调用实验脚本时，请保持环境变量 `PYTHONPATH=.` 与 `PYTHONHASHSEED=0`。

### 原生基线与插图所需的可选工具链

| 模块 / 实验 | 所需外部工具链 | 对应目录 |
|---|---|---|
| 原生 JMT 对照 | Rust（`cargo` 1.93.0+），锁定依赖 `jmt 0.12.0` | [`screening/native_jmt/`](../screening/native_jmt/README.md) |
| 原生 IAVL / ICS-23 对照 | Go（`go` 1.25.6 或更高），锁定依赖 `iavl v1.3.6` 与 `ics23 v0.10.0` | [`screening/native_iavl/`](../screening/native_iavl/README.md) |
| 原生 Authentikit (CCS 2025) 对照 | OCaml（`ocamlopt` 5.5+ / 4.14.2+），编译 `veri-auth` 提交 `24c41ec37e5f12f75a40b00c65b787dea63810b0` | [`results/authentikit/native/`](../results/authentikit/native/INTERFACE.md) |
| 十六叉 MPT 对照 | Python 3.13 + `trie==3.1.0` | [`results/month-mpt/requirements-mpt.txt`](../results/month-mpt/requirements-mpt.txt) |
| Uniswap V2 池储备交易队列（补充材料 S-3.3） | `duckdb==2.0.0` + `numpy`（可用 `uv run --with duckdb==2.0.0`） | [`results/uniswap-v2-swaps/replay.py`](../results/uniswap-v2-swaps/replay.py) |
| 链上原始数据采集脚本 | `eth-abi` + `eth-hash[pycryptodome]`（ENS 另需 `pyarrow`） | [`data/raw/`](../data/raw) |
| 独立插图 | TeX Live，含 `latexmk`、`standalone`、TikZ 和 PGFPlots | [插图源文件](figures/source) |

### 实测平台与预计耗时

| 项目 | 记录的环境 |
|---|---|
| 机器 | Apple M5（arm64），10 核 CPU，16 GB 内存，macOS 27；不需要 GPU |
| 其他平台 | 未实测。JMT 缓存计费使用 macOS 的 `malloc_size`，因此该基线目前需要在 macOS 上运行 |
| 语言 | Python 3.14.3、Rust 1.93.0、Go 1.25.6（`go.mod` 声明）、OCaml 5.5.2、uv 0.9.28 |
| 插图 | TeX Live 2026、pdfTeX 1.40.29、latexmk 4.87 |
| 磁盘 | 仓库与 Python 环境约 0.4 GB。恢复证据另需 1.0 GB 压缩包和 1.2 GB 解压文件。八份上游 ENS 归档另需 4.4 GB |

| 步骤 | 本机耗时 |
|---|---|
| `make test` | 约 1 秒 |
| `make audit` | 约 7 秒 |
| `make figures` | 约 3 秒 |
| 主回放，七种方法，每日清空，一轮 | 约 1 分钟，内存峰值 0.55 GB |
| 主回放，四种清空周期，三轮 | 约 12 分钟，按上一行估算 |
| 其他基线与公开数据采集 | 未完整计时。采集速度取决于端点限额 |

流量字节、根和答案摘要是确定值，应完全一致。CPU 时间受机器和负载影响。相近方法的配对 CPU 差在记录机器上也会跨零，例如相对带缓存紧凑多证明为 −0.19 至 +0.30 秒，因此应比较方向和范围，不要求秒数相同。

---

## 2. 离线核验

克隆仓库后可运行单元测试和账本核对。四项查询调度集成测试需要 `data/raw/farcaster-daily/` 下的 `initial.json.gz` 和 `trace.jsonl.gz`。缺少任一文件时会跳过这四项，数据准备步骤见[日回放轨迹说明](../data/raw/farcaster-daily/trace-README.md)。

```sh
# 1. 运行测试
make test

# 2. 离线核对 Farcaster 30 天（0/1/3/7 天清空）8 条对齐账本、
#    14 份故障恢复账本、服务端资源账本与 Authentikit 汇总
make audit

# 3. 复算换址与同址重查报文形态分解（补充材料表 S-III）
.venv/bin/python results/repeat-wire/summarize.py

# 4. 复算签名核验服务的同树选层消融账本（论文表 4）
.venv/bin/python results/cache-lifetime/service.py
```

### 恢复未入 Git 的文件

证据清单列出 `evidence.tar.gz` 中的 2,772 个文件（解压后 1.2 GB）和八份上游 ENS 归档（4.4 GB）。获取方式有两种：

1. **重建**：用第 3 节的命令从公开来源重建输入。上游归档地址见[清单](archive/EVIDENCE_MANIFEST.csv)的 `upstream_url` 列。
2. **解包**：使用 `evidence.tar.gz`。它目前没有公开下载地址，需向作者索取。其 SHA-256 应为 `55c98b732a938738beb3487b0fbfd18c987d257c7bfafdaa0755f8f72dc64ee7`，记录见 [`archive/PACKAGING.json`](archive/PACKAGING.json)。在仓库根目录解压，文件会回到原路径：

```sh
shasum -a 256 work/downloads/evidence.tar.gz
tar -xzf work/downloads/evidence.tar.gz
```

按清单核对解压后的文件：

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

清单中标记为 `git` 的条目对应打包时的源码快照。`data/raw/mixed-access/social/replay.py` 的哈希早于包名改为 `acrimp` 的提交，与当前文件不符。

完整测试要求 `data/raw/farcaster-daily/` 下的 `initial.json.gz` 和 `trace.jsonl.gz` 都存在，此时 `make test` 应报告 141 项测试且没有跳过。缺少时会跳过四项调度测试。

### 已知的源码哈希不符

三份冻结清单共 25 条，17 条匹配，8 条不符，涉及六个文件。因此，下列命令预期会对表中条目报告 `FAILED` 并以错误状态退出：

```sh
shasum -a 256 -c results/fresh72/controls-freeze.sha256
shasum -a 256 -c results/fresh72/frozen-sources.sha256
shasum -a 256 -c results/independent-confirmation/policies.sha256
```

| 文件 | 所在清单 | 当前 SHA-256 | 冻结 SHA-256 |
|---|---|---|---|
| `screening/binding_workloads/adaptive_fused.py` | C, F, P | `f8edfe8d84027dac274c862f49f727de405cf93550550bc16311d48560a1f148` | `489c732eb83e669a197b7381a4314bf5b05058de0d76befb51b777e6ac317fc8` |
| `screening/binding_workloads/hybrid_engine.py` | F | `2eabc8a508a3e855a262d85332bee9368475d5dd3df83cd2a60026de3f35f37b` | `e1efac9caed36f01d8eb8a45f2400c54b2aac1c436c109956e8592457136df38` |
| `screening/binding_workloads/policies.py` | P | `43f9a0fddc0d65ac37e449063ce25383bbdb5a45f4feccb642361e7ca41ef031` | `5d0ec71bdebc01e92800d8c2ca6a4965d1e1db1ef2cb1a7cb196bc66843ccc52` |
| `screening/binding_workloads/rival.py` | P | `820f8c370dea500a1dff3f03563eae215a8f508b019f3526d3aed648d1fef09d` | `777298892d8fec83b25058fb9606d8efd9169dbfb46b8eeefad240dde81efbe1` |
| `screening/daily_binding/auth.py` | P | `4fd3b49dc823333474de50138749e802f3eb383b03b803855ad2d65c06002f4a` | `874763eed4f75d7ec7423b8f465b92561f69413b96ba974285dcf2d9b43e67f8` |
| `screening/daily_binding/replay.py` | P | `cbef2631a922521d489acdbcd1b1e6eebe9679a83b634419cced96efb18393ac` | `42b20880d804714101b05ef380d72689a5ce95c754dce97e9cbd13894c722ef8` |

C = `results/fresh72/controls-freeze.sha256`，F = `results/fresh72/frozen-sources.sha256`，P = `results/independent-confirmation/policies.sha256`。

差异在首次导入 Git 时或更早就已存在。六个文件的冻结版本尚未找到，原因不明。**我们不宣称当前代码与产生这两组结果的代码逐字节一致。** 原清单保持不变。

- **影响范围：** 72 小时走查窗对照（`results/fresh72/`）和 USDC 确认实验（`results/independent-confirmation/`）的预冻结声明。其他回放也会导入其中部分模块，但不由这些清单描述。
- **2026-12-29 复查：** 我们用当前代码重跑了 USDC 两种会话划分、72 小时对照和 72 小时带路由回放的第 0 轮。请求与答复字节、缓存峰值和根均与已存账本一致；存有逐查询账本的，逐笔字节也一致。只有计时列不同。这支持流量数字，但不能还原冻结源码或当时的 CPU 计时。

从公开区块链档案重建输入的步骤见第 3 节。

---

## 3. 公开数据来源与采集重建（大体积原始数据不入 Git）

为保持 Git 仓库轻量，数 GB 的原始链上事件流、调用帧和全量中间归档未上传至 Git，而是提供完整的公开数据源链接、区块区间、合约地址及自动化采集/导出脚本，所有口径均可对照 [`archive/EVIDENCE_MANIFEST.csv`](archive/EVIDENCE_MANIFEST.csv) 逐项校验。

| 数据集 / 负载 | 所在链与合约 / 档案 | 精确区间与规模 | 公开上游来源链接 | 本地采集与导出入口 |
|---|---|---|---|---|
| **Farcaster 30 天主轨迹**（表 3–4、图 6、补充表 S-II–S-VI） | Optimism `IdRegistry`（`0x00000000fc6c5f01fc30151999387bb99a9f489b`） | 区块 `[112,034,650, 113,330,650)`（2023-11-11 至 12-11 UTC）；66,513 读（含签名服务 33,784 笔）、15,290 写组 | [SQD Optimism Portal](https://portal.sqd.dev/datasets/optimism-mainnet/stream) · [Optimism 官方 RPC](https://mainnet.optimism.io) · [IdRegistry.sol](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/IdRegistry.sol) | [`data/raw/farcaster-full/`](../data/raw/farcaster-full/README.md) · [`data/raw/farcaster-full-reads/`](../data/raw/farcaster-full-reads/README.md) · [`results/cache-lifetime/data-export.py`](../results/cache-lifetime/data-export.py) |
| **Farcaster 72 小时三窗**（表 S-V(B) 32 MiB 扫描、图 3 走查、第 7.2 节留出签名服务） | Optimism `IdRegistry` 与 `SignedKeyRequestValidator` | 容量扫描窗 `[115,922,650, 116,052,250)`（60,634 读）；走查窗 `[116,052,250, 116,181,850)`（36,531 读）；留出服务窗 `[116,181,850, 116,311,450)`（30,635 / 15,150 读） | 同上 Optimism 来源 + [SignedKeyRequestValidator.sol](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/validators/SignedKeyRequestValidator.sol#L82-L110) | [`data/raw/farcaster-pickle-holdout/`](../data/raw/farcaster-pickle-holdout/README.md) · [`data/raw/farcaster-next72h/`](../data/raw/farcaster-next72h/README.md) · [`data/raw/farcaster-caller-confirm72h/`](../data/raw/farcaster-caller-confirm72h/README.md) |
| **USDC Disperse（92 天 Q4 与 3 天无写窗）**（补充表 S-VII(A)） | Ethereum `Disperse` 与 `FiatTokenV1` (USDC) | 2025 Q4 区块 `[23,479,244, 24,136,052]`（20,354 笔检查、126 写组）；2026-01-01–03（576 笔） | [Disperse.sol](https://github.com/banteg/disperse/blob/15fa895bf05478a95f8fe1af11746fae2551292e/brownie-disperse/contracts/Disperse.sol) · [FiatTokenV1.sol](https://github.com/circlefin/stablecoin-evm/blob/v2.2.0/contracts/v1/FiatTokenV1.sol) · SQD / PublicNode RPC | [`data/raw/independent-confirmation/`](../data/raw/independent-confirmation/README.md) · [`data/raw/disperse-cross-service/`](../data/raw/disperse-cross-service/README.md) |
| **UBI / Proof of Humanity v1**（第 7.3 节与补充 S-3.1 高换址负例） | Ethereum `UBI` 与 `ProofOfHumanity` | 区块 `[13,400,000, 13,600,000)`（扩展窗 6,942 读、覆盖 6,252 个钱包、503 次变更事务） | [UBI.sol](https://github.com/DemocracyEarth/ubi/blob/master/contracts/UBI.sol) · [ProofOfHumanity.sol](https://github.com/Proof-Of-Humanity/Proof-Of-Humanity/blob/master/contracts/ProofOfHumanity.sol) · [SQD Ethereum](https://sqd.dev/chains/ethereum/) · [CryptoHouse](https://crypto.clickhouse.com/) | [`data/raw/cross-service-identity/`](../data/raw/cross-service-identity/README.md) |
| **ENS 解析器 / 钱包 / 到期**（补充表 S-VII(B) 与跨业务边界） | Ethereum ENS 公共解析器与 `.eth` 注册表 | 2023-08-28–09-04（5,838 次解析器写）；区块 `[18,060,000, 18,110,000)`（14,902 次到期写）；512 / 2,048 次模拟读 | [`gskril/ens-data` (`snapshot-2026-10-26`)](https://github.com/gskril/ens-data/releases/tag/snapshot-2026-10-26) · [`pragseclab/ens-dropcatching`](https://github.com/pragseclab/ens-dropcatching/tree/b852c1ff9b754724b37735e2769f4e03f59e074f) · [SQD Ethereum](https://sqd.dev/chains/ethereum/) · [CryptoHouse](https://crypto.clickhouse.com/) · [AWS ETH](https://github.com/aws-solutions-library-samples/guidance-for-digital-assets-on-aws/blob/main/analytics/README.md) | [`data/raw/ens-pilot/`](../data/raw/ens-pilot/protocol.md) · [`data/raw/ens-cross-service/`](../data/raw/ens-cross-service/README.md) · [`results/ens-controlled/dataset.md`](../results/ens-controlled/dataset.md) |
| **Uniswap V2 Router02**（补充材料 S-3.2） | Ethereum `UniswapV2Router02` 与 `Factory` | 区块 `[11,000,000, 11,010,000)`（9,127 次 `getPair`、322 次建池） | [SQD Ethereum](https://sqd.dev/chains/ethereum/) 与以太坊 RPC | [`results/uniswap-v2-router02/collect.py`](../results/uniswap-v2-router02/collect.py) |
| **Uniswap V2 池储备交易队列**（补充材料 S-3.3、表 S-VIII） | Ethereum `UniswapV2Pair` 单日新池队列（2025-06-01 UTC） | 326 个新池、44,065 笔严格读（敏感性全序 44,353 笔）、45,600 次写 | [AWS Public Blockchain Parquet (`2025-06-01`)](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2025-06-01/part-00000-b650fcbd-aaea-4b65-bc44-bcf4e43cd597-c000.snappy.parquet)（SHA-256 `e15e2a38...`） · [UniswapV2Pair.sol](https://github.com/Uniswap/v2-core/blob/master/contracts/UniswapV2Pair.sol) | [`results/uniswap-v2-swaps/replay.py`](../results/uniswap-v2-swaps/replay.py) |

### 常用原始数据采集与导出命令示例

**重建 Farcaster 30 天规范化回放输入（`work/cache-lifetime/inputs.tsv`）：**

```sh
# 1. 拉取并解码 Optimism IdRegistry 全量事件（需公开 OP RPC / SQD 访问）
.venv/bin/python data/raw/farcaster-full/collect.py
.venv/bin/python data/raw/farcaster-full/decode.py --verify --batch 600 --workers 7
.venv/bin/python data/raw/farcaster-full/crosscheck.py

# 2. 拉取并解码 Optimism 合约调用执行帧
.venv/bin/python data/raw/farcaster-full-reads/long_calls.py
.venv/bin/python data/raw/farcaster-full-reads/decode_long.py --verify

# 3. 导出 30 天规范化输入并校验清单摘要（results/cache-lifetime/data-manifest.json）
.venv/bin/python results/cache-lifetime/data-export.py
```

**重建 Farcaster 72 小时窗输入（容量扫描、走查、留出服务）：**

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

**重建 USDC Disperse (Q4 2025) 与 UBI (Proof of Humanity v1)：**

```sh
# USDC Disperse Q4 2025（离线从 data/raw/independent-confirmation/ 归档原件重建并核对）
.venv/bin/python -m screening.binding_workloads.independent_source

# UBI Proof of Humanity v1（在 data/raw/cross-service-identity/ 下按序执行）
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python acquire.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python enumerate_ch.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python enumerate.py)
(cd data/raw/cross-service-identity && uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python export.py)
```

---

## 4. 论文与补充材料图表到代码/账本的精确映射

下表沿用论文与补充材料的图表编号，便于查找实验账本和运行命令。

所有命令均在仓库根目录执行，先做一次设置：

```sh
export PYTHONPATH=. PYTHONHASHSEED=0
```

单元格内每条命令相互独立，可逐条复制。回放需要第 3 节所述的输入。

| 论文 / 补充材料图表 | 对应内容 | Git 已跟踪结果账本 | 复现驱动 / 命令 |
|---|---|---|---|
| **表 1–2、表 S-I** | 协议对比、负载汇总、对照实现身份 | [数据来源](#3-公开数据来源与采集重建大体积原始数据不入-git) · [对照来源](#6-对照实现来源与账本标识符对照) | 说明性表格，无需回放 |
| **补充 S-1.1 节** | 快照同步的容量判定 | [`hybrid_engine.py`](../screening/binding_workloads/hybrid_engine.py) | 协议说明，无需回放 |
| **图 1** | 目录层次与验证路径 | [`fig-index-path.tex`](figures/source/fig-index-path.tex) (示意图，无数据输入) | `make figures`<br>输出: `work/figures/fig-index-path.pdf` |
| **图 2** | 三方架构与信任边界 | [`fig-architecture.tex`](figures/source/fig-architecture.tex) (示意图，无数据输入) | `make figures`<br>输出: `work/figures/fig-architecture.pdf` |
| **图 4** | 选层与重建流程 | [`fig-pipeline.tex`](figures/source/fig-pipeline.tex) (示意图，无数据输入) | `make figures`<br>输出: `work/figures/fig-pipeline.pdf` |
| **图 5** | 端到端验证逻辑 | [`fig-verification-paths.tex`](figures/source/fig-verification-paths.tex) (示意图，无数据输入) | `make figures`<br>输出: `work/figures/fig-verification-paths.pdf` |
| **图 3**（第 4.1 节） | 第 3,630 与 3,636 笔实测走查（+14 B / −32 B，净省 18 B） | [`results/farcaster-pair/wire.csv`](../results/farcaster-pair/wire.csv) · [`wire.json`](../results/farcaster-pair/wire.json) · [`fig-walkthrough.tex`](figures/source/fig-walkthrough.tex) | `.venv/bin/python results/farcaster-pair/replay.py` |
| **表 3 与图 6(a)**（第 7.1 节） | Farcaster 30 天：ACRIMP 对紧凑多证明、PICKLE、Miller、JMT 及选层对照 | [`results/cache-lifetime/analysis-comparison.csv`](../results/cache-lifetime/analysis-comparison.csv) · [`analysis-pairs.csv`](../results/cache-lifetime/analysis-pairs.csv) | `.venv/bin/python results/cache-lifetime/replay.py --rep 0`<br>`.venv/bin/python results/cache-lifetime/replay.py --rep 1`<br>`.venv/bin/python results/cache-lifetime/replay.py --rep 2`<br>`.venv/bin/python results/cache-lifetime/replay_checks.py` |
| **图 6**（第 7.1 节） | 量化总览，分图 (a) 与 (b) | [`fig-empirical-overview.tex`](figures/source/fig-empirical-overview.tex) · [逐查询账本](../results/cache-lifetime/outputs) | 见[刷新图 6](#刷新图-6) |
| **表 3 与表 S-II** | Authentikit (CCS 2025) 专用读取与通用缓存 OCaml 原生对照 | [`results/authentikit/summary.csv`](../results/authentikit/summary.csv) · [`paired-runs.csv`](../results/authentikit/paired-runs.csv) | `(cd results/authentikit/native && python3 build.py && python3 check.py)`<br>`python3 results/authentikit/replay.py --rep 1 2 3`<br>`python3 results/authentikit/analysis.py` |
| **表 3 与表 S-II** | 原生 Go IAVL / ICS-23 对照 | [`results/native-iavl/summary.json`](../results/native-iavl/summary.json) · [`answer-mix.csv`](../results/native-iavl/answer-mix.csv) | `.venv/bin/python results/native-iavl/run.py`<br>`.venv/bin/python results/native-iavl/answer-mix.py` |
| **表 3 与表 S-II** | 十六叉 MPT 对照（`py-trie 3.1.0`，Python 3.13） | [`results/month-mpt/summary.json`](../results/month-mpt/summary.json) · [`runs.csv`](../results/month-mpt/runs.csv) | `work/rival-mpt-venv/bin/python results/month-mpt/run.py`<br>`work/rival-mpt-venv/bin/python results/month-mpt/check.py` |
| **表 3** | 原生 Rust JMT（`jmt 0.12.0`）对照 | [`results/cache-lifetime/jmt-summary.csv`](../results/cache-lifetime/jmt-summary.csv) · [`jmt-runs.csv`](../results/cache-lifetime/jmt-runs.csv) | `.venv/bin/python results/cache-lifetime/jmt-run.py` |
| **表 3** | Kim 已验证祖先移植及单槽叠加旁支选层反例 | [`results/kim-ancestor/summary.csv`](../results/kim-ancestor/summary.csv) · [`diagnostics.csv`](../results/kim-ancestor/diagnostics.csv) | `.venv/bin/python results/kim-ancestor/freeze.py`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 0`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 1`<br>`.venv/bin/python results/kim-ancestor/replay.py --rep 2`<br>`.venv/bin/python results/kim-ancestor/summarize.py`<br>`.venv/bin/python results/kim-ancestor/diagnose.py` |
| **表 3 与表 S-V(A)** | $V^2$FS 页缓存机制、普通点证明、限深 $\le 1/\le 2$ 消融 | [`results/system-factors/extended-comparison.csv`](../results/system-factors/extended-comparison.csv) | `.venv/bin/python results/system-factors/extended.py 0`<br>`.venv/bin/python results/system-factors/extended.py 1`<br>`.venv/bin/python results/system-factors/extended.py 2`<br>`.venv/bin/python results/system-factors/extended_summary.py` |
| **表 S-III** | 整月状态转移分类与同址重查报文形态拆解 | [`results/repeat-wire/scopes.csv`](../results/repeat-wire/scopes.csv) · [`repeat-shapes.csv`](../results/repeat-wire/repeat-shapes.csv) | `.venv/bin/python results/repeat-wire/summarize.py`<br>`.venv/bin/python results/repeat-wire/capture.py` |
| **表 4、图 6(b)、表 S-IV** | 签名核验服务同树选层消融及各调用方原始字节 | [`results/cache-lifetime/service.csv`](../results/cache-lifetime/service.csv) · [`service-mechanism-summary.json`](../results/cache-lifetime/service-mechanism-summary.json) | `.venv/bin/python results/cache-lifetime/service.py`<br>`.venv/bin/python results/cache-lifetime/figure6_data.py`<br>`.venv/bin/python -B results/cache-lifetime/service-mechanism-replay.py` |
| **表 S-V(A)** | 保留内部节点直接复用年龄账本与每笔清空对照（`48,331,142 B`） | [`results/cache-lifetime/reuse-age.csv`](../results/cache-lifetime/reuse-age.csv) · [`cold-control.json`](../results/cache-lifetime/cold-control.json) | `.venv/bin/python results/cache-lifetime/reuse_age.py`<br>`.venv/bin/python results/cache-lifetime/cold-control.py` |
| **表 S-VI** | 每日清空换址查询按全局写入组数分层 | [`results/system-factors/activity.csv`](../results/system-factors/activity.csv) | `.venv/bin/python results/system-factors/activity.py`<br>`.venv/bin/python results/system-factors/activity_report.py` |
| **表 S-V(B)** | 缓存容量扫描（256 KiB–4 MiB）与受控 1 Mbit/s TCP 传输延迟 | [`results/system-factors/capacity-summary.csv`](../results/system-factors/capacity-summary.csv) · [`network-paired.csv`](../results/system-factors/network-paired.csv) | `.venv/bin/python results/system-factors/capacity-run.py python 0`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 0`<br>`.venv/bin/python results/system-factors/capacity-run.py python 1`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 1`<br>`.venv/bin/python results/system-factors/capacity-run.py python 2`<br>`.venv/bin/python results/system-factors/capacity-run.py jmt 2`<br>`.venv/bin/python results/system-factors/capacity-summary.py`<br>`.venv/bin/python results/system-factors/network-run.py`<br>`.venv/bin/python results/system-factors/network-report.py` |
| **第 7.2 节与表 S-V(B)** | 72 小时 Farcaster 窗扩展扫描至 32 MiB（比 JMT 少 `36.96%`；0/25 个会话切换） | [`results/cache-curve/curve.csv`](../results/cache-curve/curve.csv) · [`results/native-jmt/cache-budget.md`](../results/native-jmt/cache-budget.md) | 见[重建 32 MiB 扫描](#重建-32-mib-扫描) |
| **表 S-V(C)** | 单端故障恢复（66 / 663 次注入）与无故障服务端内存/CPU 测量 | [`results/session-recovery/comparison.csv`](../results/session-recovery/comparison.csv) · [`results/session-resources/memory-summary.csv`](../results/session-resources/memory-summary.csv) | `.venv/bin/python results/session-recovery/replay.py`<br>`.venv/bin/python results/session-recovery/summarize.py`<br>[第 5.3 节](#53-敏感性分析受控-tcp-传输故障恢复与服务端资源开销)<br>`.venv/bin/python results/session-audit/verify.py` |
| **表 S-VII(A)** | USDC Disperse 共享与按付款人隔离会话（同路由紧凑证明、立即同步、PICKLE） | [`results/hybrid-4k/smallpage-cached-summary.csv`](../results/hybrid-4k/smallpage-cached-summary.csv) · [`results/compact-audit/system.csv`](../results/compact-audit/system.csv) | `.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 0 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 1 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc run 2 --cached`<br>`.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary --cached`<br>`.venv/bin/python -m screening.binding_workloads.compact_router caller`<br>`.venv/bin/python -m screening.binding_workloads.compact_router payer` |
| **表 S-VII(B)** | ENS 受控解析器实验（5 档重查率 $\times$ 5 种子） | [`results/ens-controlled/method-summary.csv`](../results/ens-controlled/method-summary.csv) · [`paired-gaps.csv`](../results/ens-controlled/paired-gaps.csv) | `.venv/bin/python -m screening.binding_workloads.ens_controlled_trace`<br>`.venv/bin/python -m screening.binding_workloads.ens_controlled_bench`<br>`.venv/bin/python -m screening.binding_workloads.ens_controlled_figures` |
| **第 7.2 节（留出窗）、第 7.3 节与补充 S-3.1** | 72 小时留出 Farcaster 服务窗（第 7.2 节，714 次首次复用）；UBI 负例对照、Q4 USDC 局部对照、3 天 USDC（第 7.3 节与补充 S-3.1） | [`results/cross-service/bench-ubi-ext-summary.csv`](../results/cross-service/bench-ubi-ext-summary.csv) · [`real-service-table.md`](../results/cross-service/real-service-table.md) | [第 5.4 节](#54-跨业务实验usdcensubi留出-farcaster-与-uniswap-v2) |
| **补充材料 S-3.2** | 预先指定的 Uniswap V2 Router02 外部验证（`9,127` 笔读取） | [`results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv`](../results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv) | `uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/collect.py`<br>`uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/build_input.py`<br>`uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/crosscheck.py`<br>`.venv/bin/python results/uniswap-v2-router02/replay.py` |
| **补充材料 S-3.3 与表 S-VIII** | Uniswap V2 池储备高频交易队列（`44,065` 笔严格读取） | [`results/uniswap-v2-swaps/result.json`](../results/uniswap-v2-swaps/result.json) | `uv run --no-project --with duckdb==2.0.0 --with numpy python -B results/uniswap-v2-swaps/replay.py work/real-chain/day.logs.parquet` |

#### 重建 32 MiB 扫描

`cache_curve_figures` 只汇总已有账本并绘图。下列命令先生成这些账本。它们会覆盖已跟踪文件，请在仓库副本中运行。32 MiB 下 72 小时 Farcaster 的预期总量为 ACRIMP 19,475,433 B、JMT 30,893,367 B。

```sh
# 准备输入和原生程序
export PYTHONPATH=. PYTHONHASHSEED=0 CARGO_TARGET_DIR=/tmp/acrimp-jmt-target
cargo build --release --locked --manifest-path screening/native_jmt/Cargo.toml
.venv/bin/python -m screening.binding_workloads.native_jmt_inputs

# ACRIMP 各预算（KiB）各跑一次，32768 即 32 MiB
for budget in 384 512 1024 4096 32768; do
  for workload in farcaster caller payer; do
    .venv/bin/python -m screening.binding_workloads.native_jmt_proofcache "$workload" "$budget" 0 "results/native-jmt/ours-$workload-$budget-0.json"
  done
done

# JMT 的 64、128、256、512 KiB 与 1、4、32 MiB，写入 results/native-jmt/raw-runs.csv
.venv/bin/python screening/native_jmt/replay.py /tmp/acrimp-jmt-target/release/proofcache-native-jmt

# JMT 的 384 KiB，每次输出一条 CSV 记录，对应 results/native-jmt/jmt-384.csv
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-farcaster.tsv farcaster caller cache 393216
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-usdc.tsv usdc caller cache 393216
/tmp/acrimp-jmt-target/release/proofcache-native-jmt results/native-jmt/inputs-usdc.tsv usdc payer cache 393216

# 1 MiB 配对计时，以及其他方法的全部预算
.venv/bin/python -m screening.binding_workloads.native_jmt_paired /tmp/acrimp-jmt-target/release/proofcache-native-jmt
for rep in 0 1 2; do
  for workload in farcaster usdc-caller usdc-payer; do
    .venv/bin/python -m screening.binding_workloads.cache_curve_controls "$workload" --rep "$rep"
  done
done
.venv/bin/python -m screening.binding_workloads.cache_curve_controls summary

# 将上述账本汇总到 results/cache-curve/curve.csv 并绘图
.venv/bin/python -m screening.binding_workloads.cache_curve_figures
```

---

## 5. 分步实验复现命令

以下命令均在仓库根目录（`ACRIMP/`）下执行。

### 5.1 Farcaster 30 天主回放与选层消融

请先确认已通过 `results/cache-lifetime/data-export.py`（或证据包解压）生成 `work/cache-lifetime/inputs.tsv`。如需全新测时而非跳过已存在输出，请先将 `results/cache-lifetime/outputs/` 移至备份目录：

```sh
export PYTHONPATH=.
export PYTHONHASHSEED=0

# 主 7 臂回放（ACRIMP、内层选层、强简单叶、固定位置、PICKLE、Miller、同路由紧凑证明）
.venv/bin/python results/cache-lifetime/replay.py --rep 0
.venv/bin/python results/cache-lifetime/replay.py --rep 1
.venv/bin/python results/cache-lifetime/replay.py --rep 2
.venv/bin/python results/cache-lifetime/replay_checks.py

# 签名服务选层消融、保留节点复用年龄、每笔冷清零对照及报文归因
.venv/bin/python results/cache-lifetime/service.py
.venv/bin/python results/cache-lifetime/reuse_age.py
.venv/bin/python results/cache-lifetime/cold-control.py
.venv/bin/python -B results/cache-lifetime/service-mechanism-replay.py
.venv/bin/python results/cache-lifetime/verify.py

# 第 3,630 / 3,636 笔机制走查与同址重查报文拆解
.venv/bin/python results/farcaster-pair/replay.py
.venv/bin/python results/repeat-wire/summarize.py
.venv/bin/python results/repeat-wire/capture.py
```

### 5.2 外部基线（Authentikit、原生 JMT、原生 IAVL、十六叉 MPT、Kim 移植）

```sh
# 1. Authentikit (CCS 2025 OCaml 原生桥接)
(cd results/authentikit/native && python3 build.py && python3 check.py)
PYTHONPATH=. python3 results/authentikit/check_packets.py
PYTHONPATH=. python3 results/authentikit/check_roots.py
PYTHONPATH=. python3 results/authentikit/replay.py --rep 1 2 3
python3 results/authentikit/analysis.py

# 2. 原生 Rust JMT (jmt 0.12.0)
export CARGO_TARGET_DIR=/tmp/acrimp-jmt-target
cargo test --release --locked --manifest-path screening/native_jmt/Cargo.toml
cargo build --release --locked --manifest-path screening/native_jmt/Cargo.toml
.venv/bin/python results/cache-lifetime/jmt-run.py

# 3. 原生 Go IAVL v1.3.6 / ICS-23 v0.10.0
.venv/bin/python results/native-iavl/run.py
.venv/bin/python results/native-iavl/answer-mix.py

# 4. 十六叉 MPT（Python 3.13 + py-trie 3.1.0）
uv venv --python 3.13 work/rival-mpt-venv
uv pip install --python work/rival-mpt-venv/bin/python -r results/month-mpt/requirements-mpt.txt
work/rival-mpt-venv/bin/python results/month-mpt/run.py
work/rival-mpt-venv/bin/python results/month-mpt/check.py

# 5. Kim 已验证祖先移植及旁支选层对照
PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/kim-ancestor/freeze.py
for rep in 0 1 2; do
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/kim-ancestor/replay.py --rep "$rep"
done
PYTHONPATH=. .venv/bin/python results/kim-ancestor/summarize.py
PYTHONPATH=. .venv/bin/python results/kim-ancestor/diagnose.py
```

### 5.3 敏感性分析、受控 TCP 传输、故障恢复与服务端资源开销

```sh
# 扩展对照（限深 <= 1/2、V2FS、普通点证明、容量/次数切换）
for rep in 0 1 2; do
  PYTHONPATH=. .venv/bin/python results/system-factors/extended.py "$rep"
done
.venv/bin/python results/system-factors/extended_summary.py

# 写入间隔分层、缓存容量扫描与受控 TCP 链路传输测试
.venv/bin/python results/system-factors/activity.py
.venv/bin/python results/system-factors/activity_report.py
for rep in 0 1 2; do
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/system-factors/capacity-run.py python "$rep"
  PYTHONPATH=. PYTHONHASHSEED=0 .venv/bin/python results/system-factors/capacity-run.py jmt "$rep"
done
.venv/bin/python results/system-factors/capacity-summary.py
.venv/bin/python results/system-factors/network-run.py
.venv/bin/python results/system-factors/network-report.py

# 单端丢状态恢复与无故障服务端内存/CPU 测量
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

### 5.4 跨业务实验（USDC、ENS、UBI、留出 Farcaster 与 Uniswap V2）

```sh
# USDC Disperse（4 KiB 小页整表同步与同路由紧凑证明对照）
for rep in 0 1 2; do .venv/bin/python -m screening.binding_workloads.smallpage_usdc run "$rep" --cached; done
.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary --cached
.venv/bin/python -m screening.binding_workloads.smallpage_usdc audit-wire
.venv/bin/python -m screening.binding_workloads.compact_router caller
.venv/bin/python -m screening.binding_workloads.compact_router payer

# ENS 受控解析器实验（5 档重查率 x 5 种子）
.venv/bin/python -m screening.binding_workloads.ens_controlled_trace
.venv/bin/python -m screening.binding_workloads.ens_controlled_bench
.venv/bin/python -m screening.binding_workloads.ens_controlled_figures

# 跨业务核验（UBI、72 小时留出 Farcaster、Q4 / 3 天 USDC、ENS 钱包查询）
# VALUE_BYTES：Farcaster / ENS 传 32，UBI / USDC 传 1
.venv/bin/python -m screening.binding_workloads.cross_service_confirmation <INPUT.tsv.gz> <EXPERIMENT_NAME> --key-bytes 20 --value-bytes <32|1>
PYTHONPATH=. .venv/bin/python results/cross-service/trace_reuse.py <INPUT.tsv.gz> <EXPERIMENT_NAME>

# 补充材料 Uniswap V2 Router02（区块 [11,000,000, 11,010,000)）
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/collect.py
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/build_input.py
uv run --no-project --with eth-abi --with 'eth-hash[pycryptodome]' python results/uniswap-v2-router02/crosscheck.py
.venv/bin/python results/uniswap-v2-router02/replay.py

# 补充材料 Uniswap V2 池储备交易队列（先将 2025-06-01 AWS S3 parquet 下载至 work/real-chain/day.logs.parquet）
PYTHONPATH=. uv run --no-project --with duckdb==2.0.0 --with numpy python -B results/uniswap-v2-swaps/replay.py work/real-chain/day.logs.parquet
```

---

## 6. 对照实现来源与账本标识符对照

历史账本保留了论文定名之前的机器标识符，对应关系如下：

| 账本机器标识 | 论文正式名称 | 含义说明 |
|---|---|---|
| `proofcache` / `compact-deep` | **ACRIMP** | `proofcache` 表示完整协议（含可选快照路由器）；`compact-deep` 表示关闭快照路由器的纯局部选层臂 |
| `compact-leaf` | **强简单叶（Strong simple-leaf）** | 同树同编码同缓存对照：运行相同下探判断，但若不能到达目录叶则退回发送原前沿位置 $u$ |
| `cmp-router` | **带缓存紧凑多证明（同快照控制器）** | 增强紧凑多证明：加入地址、答案、摘要及已验证位置缓存，并共用同一快照控制器 |
| `compact-frontier` | **固定前沿（纯局部）** | 仅在原前沿位置 $u$ 省略有效缓存，不向缺失旁支内部下探 |
| `compact-depth1` / `compact-depth2` | **固定限深对照（$\le 1$ / $\le 2$ 层）** | 从缺失旁支最多允许下探 1 层或 2 层的消融对照 |

- **归档模块：** `queryscreen/` 保留单元测试和数据脚本仍在使用的早期筛选代码，不用于复现论文中的任何表或图。`screening/` 和 `scripts/archive/` 下也有部分历史模块。受支持的入口以本指南列出的命令为准。
- **原生实现与工程移植边界：** Authentikit 直接调用作者 OCaml 证明器与验证器（`veri-auth` 提交 `24c41ec`）；JMT 调用 Rust `jmt 0.12.0`；IAVL 调用 Go `iavl v1.3.6` + `ics23 v0.10.0`；十六叉 MPT 调用 `py-trie 3.1.0`。以上四项均保留各自原生树结构与验证逻辑，由本基准提供同等预算的会话传输缓存。PICKLE、Miller 等人、$V^2$FS 页缓存、Kim 已验证祖先及紧凑多证明均属于在统一 4 KiB 目录布局与字节/CPU 口径下的机制移植。

---

## 7. 重新编译独立插图

在仓库根目录执行 `make figures`。六张矢量 PDF 会生成在 `work/figures/`，PNG 预览见 [`docs/figures/`](figures)。

### 刷新图 6

图中数值直接写在 [`fig-empirical-overview.tex`](figures/source/fig-empirical-overview.tex) 中。重新回放后，从逐查询账本复算：

```sh
.venv/bin/python results/cache-lifetime/figure6_data.py
make figures
pdftoppm -png -r 200 -singlefile work/figures/fig-empirical-overview.pdf docs/figures/fig-empirical-overview
```

第一条命令会输出两个分图的数值；如果与图源不一致，会报错退出。此时把输出的百分比填入图源的坐标和标签，再运行一次。
