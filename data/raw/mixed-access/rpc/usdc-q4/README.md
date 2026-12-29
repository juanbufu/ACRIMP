# USDC 冻结名单：2025 年第四季度独立确认

以太坊主网 2025-10-01 至 12-31 UTC 对应区块 23,479,244 至 24,136,052，含两端。期初 250 个地址，逐项等于 [9 月末名单](../usdc-september/final.json)。期间有 122 笔加入和 4 笔解除，其中 38 次加入当时已经冻结的地址。实际改变名单 88 次，按月分别为 19、67、2 次。期末 330 个地址。全期没有代理升级。[期初](initial.json) · [交易有序更新](updates.json) · [期末](final.json) · [四个边界区块核验](boundaries.json)

整段拆为 83 个连续区间，每段分别从两个不同的 JSON-RPC 端点获取 USDC 代理的 Blacklisted、UnBlacklisted、Upgraded 事件；核对块和交易身份、块内位置、全部 topics、data 后写入。另将全部 126 条与 Routescan 的独立索引比较，条目相同。用两个 archive RPC 在期末分别核验历史上出现过的全部 438 个候选和控制地址，加上每次更新后的目标地址，合计 1,128 项 `isBlacklisted` 结果，全部相符。[区间核验](log-audit.json) · [状态核验](state-audit.json) · [链上分段](chunks/)

本目录运行 `python3 replay.py` 由原始日志重建并核对名单，再运行 `python3 check-index.py` 核对独立索引。查询顺序来自 [同一 Disperse 入口的季度记录](../../batch-q4/protocol.md)。
