# 2025 年 9 月 Disperse–USDC 独立确认月

同一 Ethereum 主网合约、同一 disperseToken 入口、同一原生 USDC 的直接调用。主实验完成后取顺接的首个完整日历月。时间范围和成功、失败、重复地址的纳入条件见[固定口径](protocol.md)。

Blockscout 列出 601 笔这一入口的直接交易。逐笔核对 calldata 后，148 笔指定 USDC；147 笔成功逐个转账。对独立 USDC 入账日志从筹款端反查的交易哈希集合相同，回执中的收款人、顺序和每笔整数金额逐项与该入口的实际参数一致。另 1 笔在付款人筹资阶段因 USDC 余额不足而回滚，调用树显示未执行任何收款人检查。[全入口索引](all-direct-index.json.gz) · [原始交易与回执](source-transactions-and-receipts.json.gz) · [独立筹款事件](inflow-index.json.gz) · [失败调用树](failed-execution-traces.json.gz)

主名单轨迹为 **147 批、71 名付款人**。原始收款腿 2,462 条，每批去重后合计 1,999 个地址查找。每批 q 从 1 到 275；94 批 q≤8，2 批 q≥128，其余 51 批在中间。逐批按区块及交易序号排序，在 q≤8 与 q>8 之间切换 71 次。笔数最多的付款地址与前三个月相同，这个月实际有 10 笔。[实际查询顺序](queries-attempted.json) · [主季度业务含义与来源](../batch/README.md)

本目录运行 `uv run --no-project --with pycryptodome --python 3.13 python recover.py`。该脚本使用同一套枚举、逐项核验和失败前缀识别算法，所有产物与缓存分开。区块前后边界已据历史区块头时间独立核实。[真实区块边界](utc-boundaries.json)
