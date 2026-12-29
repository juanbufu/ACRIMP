# PICKLE 真实时间留出集：Farcaster IdRegistry，连续 72 小时

[比较方案](../../../results/pickle-comparison/protocol.md) 在新窗解码完成前固定起点。这里取 OP 主网 115922650–116052249（两端均含），即 2024-02-09 02:01:17 UTC 至 2024-02-12 02:01:17 UTC（右开）。上一段 90 天结束于 115922649，新窗首块的父哈希与该末块吻合。用于查询的合约始终是 0x00000000fc6c5f01fc30151999387bb99a9f489b。这里检验时间外复现性，两个窗口属于同一合约的连续历史。

| 数据 | 记录数 | 核实方式 |
|---|---:|---|
| 期初有效地址 | 326,989 | 直接取旧窗末块经历史 idOf 全量核验的有效绑定，FID 一一对应 |
| 登记合约日志 | 14,584 | OP 官方 RPC 与 Tenderly 独立网关按顺序逐条比对区块、交易、索引、合约、数据和 topics |
| 已提交映射变更 | 14,236 | 14,005 次注册，56 次普通变更，175 次恢复；一次恢复的两条日志合成一次变更 |
| 合约调用帧／实际读 | 61,440 / 60,634 | 顺序解码 SQD 全窗调用；60,865 个键次，30,737 项 getter 返回值与重放状态直接匹配 |
| 暂态写与回撤 | 5 组 / 5 组 | 保留失败祖先内查询所见的临时状态及对应逆写；读侧和日志侧逐组核对提交写 |
| 期末有效地址 | 340,994 | 重放全部提交写后，对三天内全部 14,376 个被更新地址执行期末归档 idOf，含 201 个期末空值，全部匹配 |

按日的提交写为 5,830、4,564、3,842。连续覆盖指登记合约事件和进入该合约的执行帧。真实 RPC 用户的链下查询日志不在数据中。回放基准根据直接合约调用方划分会话。

[旧窗边界与规范哈希](../farcaster-full/coverage.json) · [新窗分段与边界](coverage.json) · [双网关及期末核验](write-checks.json) · [读侧与回撤审计](read-audit.json)

从仓库根依次运行。写脚本生成期初状态、完整日志和提交写；读脚本按日采集，再用事件与执行结果交叉解码。运行写脚本会重新向两个公开网关验证，已下载的主网日志可复用。

```sh
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_writes.py
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py capture
.venv/bin/python data/raw/farcaster-pickle-holdout/collect_reads.py decode
```
