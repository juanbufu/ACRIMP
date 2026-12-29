# ACRIMP

[English](README.md) · **简体中文**

面向链下可验证查询的增量 Merkle 证明自适应缓存复用方法

> **状态：** 论文正在 IEEE Transactions on Cloud Computing 单盲审稿中（under review）。本仓库对应 2026-12-29 版稿件。
>
> **原始数据：** 数 GB 的原始归档未提交到 Git。`data/raw/` 下的数据集说明有 104 条链接指向这些文件，在 GitHub 网页上点击会显示 404。[复现指南](docs/REPRODUCIBILITY.zh-CN.md#恢复未入-git-的文件)说明如何恢复或重建，并核对 SHA-256。

**作者** · Xingjian Tian¹ ²、Nur Haliza Binti Abdul Wahab²、Jiageng Chen³

- ¹ 温州职业技术大学（Wenzhou Polytechnic University）
- ² 马来西亚理工大学计算学院（Faculty of Computing, Universiti Teknologi Malaysia）
- ³ 华中师范大学（Central China Normal University）

ACRIMP 减少连续链下查询所需的 Merkle 证明流量。查询所需的旁支摘要失效时，如果恰好有一个子节点的缓存仍有效，服务端就沿另一个子节点下探。下探可以在内部节点停止，后续查询可以复用已验证的内部节点摘要。验证端先依据认证过的 Merkle 根核验回复，再接纳新的缓存摘要。

![ACRIMP 架构，包括发布方、查询服务与验证端](docs/figures/fig-architecture.png)

## 主要结果

30 天 Farcaster 回放包含 66,513 次查询，每个调用方有 1 MiB 缓存，每天清空。下表统计双向应用层通信流量。

| 对照 | 统计范围 | 节省流量 |
| --- | --- | ---: |
| 完整 ACRIMP 对比采用相同快照控制器的带缓存紧凑多证明 | 全部查询 | [2.25%](results/cache-lifetime/analysis-comparison.csv) |
| 内部节点停止对比强简单叶规则，固定树、编码和缓存，关闭快照路由 | 全部查询 | [0.47%](results/comparison-design/selector.csv) |
| 同一停止规则对照 | 签名核验服务的 3,590 次换址查询 | [8.46%](results/comparison-design/selector.csv) |

收益随工作负载而变。就签名核验服务的全部查询而言，完整 ACRIMP 比带缓存的紧凑多证明多传 1.51%（[ACRIMP](results/cache-lifetime/outputs/proofcache-1d-queries.csv.gz) 与[紧凑多证明](results/cache-lifetime/outputs/cmp-router-1d-queries.csv.gz)账本）。在[受控 ENS 回放](results/ens-controlled/method-summary.csv)上，ACRIMP 的流量高于带缓存的紧凑多证明。在 Uniswap V2 Router02 轨迹上，内部节点停止与强简单叶规则[流量持平](results/uniswap-v2-router02/bench-uniswap-v2-router02-summary.csv)。

## 快速核验

在仓库根目录使用 Python 3.14 执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
make test
make audit
```

安装依赖后，单元测试和账本核对均可离线运行。查询调度集成测试在 Farcaster 日回放数据齐备时运行。[复现指南](docs/REPRODUCIBILITY.zh-CN.md)提供数据来源、完整回放命令，以及各项结果对应的账本和代码。

## 仓库结构

| 路径 | 内容 |
| --- | --- |
| [`screening/binding_workloads/`](screening/binding_workloads) | 证明选择、有序页验证、报文编码和回放实现 |
| [`acrimp/`](acrimp) | 共用 Merkle 证明工具 |
| [`queryscreen/`](queryscreen) | 已归档的早期筛选代码，供部分测试和数据脚本使用，不是复现入口 |
| [`data/raw/`](data/raw) | 数据采集脚本和数据集元数据 |
| [`results/`](results) | 回放脚本、原生基线适配和实验账本 |
| [`tests/`](tests) | 单元测试 |
| [`docs/`](docs) | 复现指南、图件、插图源文件和证据清单 |

## 引用和许可

引用条目见[英文首页](README.md#citation-and-licensing)。

- **代码：** [MIT License](LICENSE)。
- **文档、图表和派生数据：** [CC-BY-4.0](https://creativecommons.org/licenses/by/4.0/)。
- **链上公开记录、上游数据集和第三方基线：** 沿用各自的原许可与条款。

账本和原生基线程序包保留项目早期名称 `proofcache`，作为冻结标识。指南列出这些名称与[论文术语的对应关系](docs/REPRODUCIBILITY.zh-CN.md#6-对照实现来源与账本标识符对照)，以及[已知的源码哈希不符](docs/REPRODUCIBILITY.zh-CN.md#已知的源码哈希不符)。
