# Merkl 主网批量权益核验的真实调用与名单更新

2025-06-01（UTC）Ethereum 上的 Merkl Distributor 共收到 646 笔成功的直接 claim 调用。按 calldata 的 users 数组去重，645 笔涉及 1 个不同用户，1 笔涉及 5 个。小名单定义为不超过 8 个不同用户时，占 646/646。不同用户总计 618 个。该入口支持多个用户、多个 token，因而单地址比例由实测得出。690 个权益条目中，同一用户可以有多种奖励 token。一笔交易最多有 5 个条目。

- 日样本在观察名单大小之前固定。从 AWS 当天全部日志和交易扫描该合约，未按用户或命中结果抽样。代理地址由[项目主网部署记录](https://github.com/AngleProtocol/merkl-contracts/blob/main/archive/deployments/mainnet/Distributor.json)确认。[原始完整交易对象](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/transactions/date=2025-06-01/part-00000-2cd7633b-bdeb-4aeb-b516-29e82288e7d9-c000.snappy.parquet) · [原始完整日志对象](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2025-06-01/part-00000-b650fcbd-aaea-4b65-bc44-bcf4e43cd597-c000.snappy.parquet)。
- 7 笔直接 claim 回滚，单列。另有 8 笔通过其他合约间接发起的交易产生 Claimed；每笔收据涉及 1 个不同用户，因一次间接交易可以包含多次调用，未把它们当作 8 次直接查询。共 699 个 Claimed 事件，分布在 654 笔交易。
- 名单为链下生成的累积奖励权益，由链上树根承诺。690 笔成功权益条目全部从 calldata 取 user、token、amount 和实际证明；对 ABI 编码三元组做 Keccak256 并逐层排序哈希对，独立重算树根。每笔同时核对日志中的用户、token 顺序与激活时间下的已发布根。当日 3 次 TreeUpdated，覆盖前一期在内共有 4 个生效根服务过请求。[原始领取与核验合约](https://github.com/AngleProtocol/merkl-contracts/blob/main/contracts/Distributor.sol)。
- 这是权益领取所执行的正成员查询。调用会触发链上转账，读取的权益结果与历史转账全量检索语义不同。链外只读访问、未提交请求及其他应用流量均不在该调用分母中。该表可检验一个独立应用的名单规模，不能据此估计 DeBank 或历史转账查询的用户比例。当天未取得完整的奖励树叶子全集，逐条验证的范围为真实提交的叶子。
- [记录](verified-accesses.jsonl)、[根变更](updates.jsonl)、[统计](summary.json)、[原始 calldata](direct-calldata.jsonl.gz)、[合约日志](contract-logs.jsonl.gz)。prior-roots.json 记有前 3 天筛选 TreeUpdated 的公共 Routescan API 和数据。routescan-partial-first-page.json 仅记录查询接口的默认分页抽查（100 行），全部计数使用 AWS 完整日分区。

复跑时把上述两个公开 Parquet 分别下载到仓库的 work/real-chain/day.transactions.parquet 与 work/real-chain/day.logs.parquet，保留 prior-roots.json。

```sh
uv run --no-project --with duckdb==2.0.0 --with pycryptodome --python 3.13 python -m queryscreen.real_chain_merkl
```
