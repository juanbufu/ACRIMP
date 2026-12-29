# Farcaster 调用方复验的连续 72 小时轨迹

OP 主网 IdRegistry 的区块区间是 **[116181850, 116311450)**，UTC 为 **[2024-02-15 02:01:17, 2024-02-18 02:01:17)**。第一块紧接上一段已评估轨迹的末块。原来的日常窗口、90 天窗口和两个 72 小时窗口都早于本窗口。本次从先前期末全表开始，为新窗口按调用方从空验证缓存回放。两个窗口可以出现相同的调用方和键。观察来自已执行的合约调用，链外钱包自行发出的 RPC 读没有进入轨迹。[上一窗边界](../farcaster-next72h/coverage.json) · [本窗边界、块哈希和日志范围](coverage.json) · [输入清单](inputs.json)

| 内容 | 核验结果 |
|---|---:|
| 连续覆盖区块 / 有目标合约帧的区块 | 129,600 / 7,791 |
| 合约调用帧 / 实际目录读 / 地址键次 | 31,080 / 30,635 / 30,882 |
| 有读取的交易 / 不同直接调用方 | 8,182 / 19 |
| 注册 / 普通转移 / 恢复 | 7,264 / 30 / 217 |
| 提交的映射写组 / 暂态写组 / 回滚写组 | 7,511 / 2 / 2 |
| 期初 / 期末有效映射 | 348,999 / 356,263 |
| 两个 RPC 逐字段一致的登记日志 / 归档块哈希交叉核对 | 7,810 / 7,025 个日志块 |
| 独立核对的期末变更地址 / 其中期末已无登记 | 7,655 / 230 |
| 链上 getter 返回值 / 成功签名校验读的对账 | 15,320 / 7,722 |

SQD 以连续游标提取三个完整日的合约帧，每个请求区间检查返回的最后块。Optimism 和 Tenderly RPC 对全部登记日志的八个核心字段取得一致结果。两笔含未提交临时写的交易通过 debug_traceTransaction 核实回滚的祖先调用。回放逐条检查读到的值、写入顺序和期末全表，对所有在窗口中被修改的地址另行批量执行期末 eth_call 核对。[原始帧](days/) · [逐日解码与回查计数](read-audit.json) · [暂态写证据](rollback/) · [独立期末核对](write-checks.json)

窗口内发生过一次实际暂停。2024-02-15 06:40:13 UTC 在区块 116190218 执行 pause()，17:01:47 UTC 在区块 116208865 执行 unpause()。两条记录均由同一管理员触发，代码逐项核对调用、事件、交易哈希和调用者，保留原始日志。它们改变暂停状态，不写 idOf。窗口和三个日段均完整保留。首日实际查询 5,413 次，随后两日为 12,956 和 12,266 次；这是历史观测，日段间访问量不可视为恒定。[行政事件处理](pause_events.py) · [原始日志](registry-logs.jsonl.gz)

在项目根目录运行以下命令。先采集原始帧和映射变更，二者均完成后再解码和导出。inputs.tsv 与既有逐查询回放器的 I/Q/W 格式相同，以同一输入提供初始化、调用方、答案和每次写入。

```sh
.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_reads.py capture
.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_writes.py
.venv/bin/python data/raw/farcaster-caller-confirm72h/collect_reads.py decode
.venv/bin/python data/raw/farcaster-caller-confirm72h/export_inputs.py
```
