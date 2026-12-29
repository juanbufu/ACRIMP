# 独立 72 小时的 Farcaster IdRegistry 调用读取

OP 主网块 115922650–116052249（含），2024-02-09 02:01:17 至 2024-02-12 02:01:17 UTC（右开），紧接 90 天主实验。不从查询规模、调用方、交易状态或收益筛选样本。

## 数据

| 执行记录 | 数量 |
|---|---:|
| 进入 IdRegistry 的全部合约调用帧 | 61,440 |
| 实际访问地址→FID 的读请求 / 键次 | 60,634 / 60,865 |
| 单键 / 双键读 | 60,403 / 231 |
| 有读的交易 / 直接调用方地址 | 15,984 / 25 |
| 与独立日志完全一致的提交绑定变更 | 14,236 |
| 交易内临时写 / 恢复旧值 | 5 / 5 |
| 逐项核对的 getter 返回 / 有效签名返回 | 30,737 / 15,479 |
| 初始 / 期末有效绑定 | 326,989 / 340,994 |

从 SQD Portal 流式请求指向 IdRegistry 的所有调用帧、块号、交易位置、交易状态、调用路径、输入与输出。26 个互不重叠分块分别前进至末块，连续覆盖 129,600 个块。三份按日的 days/NN-calls.jsonl.gz 含原始帧。25 个直接调用方用于划分会话，未知链下 RPC 用户访问量。[SQD 查询接口](https://portal.sqd.dev/datasets/optimism-mainnet/stream)

复用原 90 天的合约解码及失败祖先检查逻辑。失败交易中五次内部成功注册，依据归档 callTracer 的祖先回滚边界应用临时写与逆写。逐项核对执行时点的预期 FID；所有提交写的块坐标、交易和值序列与独立 RPC 的日志解码相符。三天内均无需要重排返回点的登记合约嵌套写。日期固定，查询顺序保留，读实验可独立于结果表重新生成。[逐日审计及 caller 计数](read-audit.json) · [失败祖先证据](rollback/) · [原始写日志](registry-logs.jsonl.gz)

每个 decoded/NN-reads.jsonl.gz 按 (b, txi, i) 严格递增，包含真实 path 和发起该帧的 caller。先查询 q 并核验 expected，再顺序应用 writes、tentative、undo 中非空项。外部采集和 JSON 整理不在算法的 CPU 计费中，各策略共享同一输入。

```sh
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py capture
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py decode
```
