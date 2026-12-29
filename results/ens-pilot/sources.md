# ENS 试点数据来源与复核方法

预先冻结的范围和样本判据见 [protocol.md](protocol.md)。本地数据目录为 `data/raw/ens-pilot/`。

| 来源 | 用途 | 可以核对的记录 |
| --- | --- | --- |
| [SQD 主网公开档案](https://sqd.dev/chains/ethereum/) | 获取连续前缀的匹配交易、调用及祖先、解析器日志 | `pages/`、`requests.jsonl` |
| [ClickHouse CryptoHouse](https://crypto.clickhouse.com/) | 从交易执行表检索整个窗口的目标调用和祖先，以及交易回执状态、解析器日志。按已最终确定的区块哈希核对 | `ch/` |
| [AWS 公开以太坊日档](https://github.com/aws-solutions-library-samples/guidance-for-digital-assets-on-aws/blob/main/analytics/README.md) | 读取连续区块头；逐块比对相邻哈希，检查交易位置 | `ch/blocks.jsonl` |
| [Tenderly 公共主网网关](https://mainnet.gateway.tenderly.co) | 按事件主题独立读取地址事件日志；在期初和期末用历史 `addr` 调用核对每条观测记录的地址 | `archive-check/`、`boundary-batches/`、`boundary-requests.jsonl` |

回放所用的“查询”是交易执行中实际出现的一次 `addr(bytes32)` 合约调用。归属为直接调用解析器的合约地址。外层交易发起地址另计，不能据此辨认现实中的人。历史状态核验时发出的研究请求均从观测查询量中排除。

证明诊断使用一棵确定性的二叉 Merkle 树，每条记录由解析器地址、32 字节名称哈希和 20 字节 ETH 地址构成。树只包含窗口内读到或变更过的键。树的叶顺序按完整键固定，零地址也保留。每笔读都核验当时的根。每个调用方的缓存预算为 1 MiB（1,048,576 字节）。统计复用时区分上一次查询验证过的节点、其中确实在上次经网络传来的节点，以及更早查询积累的节点。只统计能够省略的 32 字节兄弟哈希。公开链上原始交易既没有传输这种证明，也没有运行 ProofCache。
