# 2025 年第四季度 Disperse–USDC 独立轨迹

在取得此前主期与 9 月确认结果后，预先固定 2025 年 10、11、12 月全部 92 天。[纳入规则](protocol.md) · [四个边界区块的时间](utc-boundaries.json)

同一主网 Disperse 合约的 disperseToken 直接调用 3,539 笔，同一 USDC 代币共 552 笔，549 笔成功、3 笔回滚。对所有 549 笔，调用数组中的实际收款人、金额、顺序全部和真实 USDC 付款回执相同。目标入口索引独立于 USDC 向 Disperse 转入的筹款事件，两个途径得到相同的成功交易哈希全集。[全量入口索引](all-direct-index.json.gz) · [单笔交易与回执](source-transactions-and-receipts.json.gz) · [筹款事件索引](inflow-index.json.gz)

3 笔回滚也实际发生了目标读取。1 笔 100 地址付款因 gas 不足回滚，前 17 个收款人确实被读取。另 2 笔原拟 1 人、2 人付款，在第一个收款人处均因黑名单检查回滚。逐笔用本期 USDC 初始成员与真实更新重建交集，并与调用树及被访问存储槽核对：两次命中的是同一个地址，即由 V2.2 隐式纳入名单的 USDC 代理合约自身。[失败前缀](failed-read-coverage.json) · [调用树及槽](failed-execution-traces.json.gz) · [阳性明细](positive-reads.json)

主轨迹共 **552 批，137 名付款人**，记录 20,354 次实际收款腿，按批去重后有 20,007 个查询地址。q 从 1 到 1,141，q≤8 有 300 批，q≥128 有 20 批，中间 232 批。相邻批次跨越 8 人分界 240 次，q≤8 与 q≥128 间直接相邻 12 次。[实际查询顺序](queries-attempted.json)

在本目录运行 `uv run --no-project --with pycryptodome --python 3.13 python recover.py` 可重新执行同一业务的取证、归并与检查，缓存目录为 work/mixed-batch-q4/。证明开销由独立策略回放计算，不参与筛选轨迹。[原型对应的链上业务及查询语义](../batch/README.md)
