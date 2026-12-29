# Disperse/USDC 2025 年 9 月冻结名单确认集

Ethereum 主网 UTC 9 月 1 日至 30 日对应区块 23,264,566 至 23,479,243，两端均含。主链头部和紧邻月份边界的四个时间戳经过两家 RPC 核实。[区块边界](boundaries.json)

[期初](initial.json)直接承接[8 月末状态](../usdc/final.json)的 240 个地址。期间 [11 笔更新](updates.json) 全部为加入冻结名单；10 次更改了集合，1 次重复加入。月内没有解除冻结或代理升级。[期末](final.json)有 250 个地址。

从 USDC 代理获取 Blacklisted、UnBlacklisted 和 Upgraded 日志，按 27 个连续区间各由两个 RPC 返回一致的链上事件，逐一核对区块号和哈希、交易和日志序号、交易哈希、合约、topics、data。11 条结果也与保存的 Routescan 响应逐条相符。另作 BlastAPI/Pocket 历史 isBlacklisted 调用，在期末验证全部 354 个历史候选与控制地址，并验证每次变更后当事地址的状态；两家服务合计 730 项返回值与回放一致。[日志核验](log-audit.json) · [历史状态核验](state-audit.json) · [逐段原始结果](chunks/)

在本目录运行 `python3 replay.py` 可重建名单并复核归档状态。
