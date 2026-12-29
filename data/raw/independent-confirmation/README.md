# Ethereum Disperse–USDC 独立业务轨迹

2025 年第四季度全部 92 天，Ethereum 主网区块 23,479,244 到 24,136,052（含首尾）。目标是 Disperse 的 disperseToken 直接付款中，每条实际执行到的 USDC 收款腿在该时刻是否命中冻结名单。每个读查询只问一个收款地址，成功转账和失败前缀均保留。USDC 自付方检查、筹款阶段检查、其他付款入口以及链下钱包 RPC 请求均不在这个选定业务流内。[纳入规则](protocol.md) · [Disperse 源码](https://github.com/banteg/disperse/blob/15fa895bf05478a95f8fe1af11746fae2551292e/brownie-disperse/contracts/Disperse.sol) · [USDC transfer 及名单检查](https://github.com/circlefin/stablecoin-evm/blob/v2.2.0/contracts/v1/FiatTokenV1.sol)

- 552 笔付款共 20,354 次读取，涉及 137 个发起付款的地址、一个直接调用 USDC 的服务合约。20,354 条包含同一付款内重复的 347 条。如果改以付款地址各自缓存，应将其明确标作部署敏感性设置。观察到真实查询与状态，读者的跨请求缓存由原型模拟。
- 从原始 calldata 解码每条有序收款腿。549 笔成功的资金来源、收款地址与金额逐项和收据比对。三笔回滚由历史 callTracer 和 prestateTracer 证据界定已执行到的前缀，合计 19 条真实读取。整个季度共 2 次命中，均与黑名单错误信息及对应地址的访问记录匹配。相比早期采用按付款去重收款人批次的 USDC 实验，本轨迹保留真实腿序、重复与单个地址的查询粒度。[原始交易、调用树和回执核验](../mixed-access/batch-q4/README.md)
- 从 250 个期初冻结地址重建。83 个连续区间各有两个端点的日志；126 条行政操作中 88 条改变状态，38 条重复设置。同一付款与名单写入从未出现在同一交易。按区块、交易、腿/日志位置排序后，逐查询对照状态真值，重建期末 330 地址，与两个 archive 端点返回的合约结果核对一致。[独立日志、索引与历史状态核对](../mixed-access/rpc/usdc-q4/README.md)
- 本次另从 Ethereum PublicNode 获取交易顺序的首、中、末三笔，以及全部三笔回滚的收据，块身份、交易位置、状态及逐项日志和已归档原始回执完全相同。[6 笔最新复核回执摘要](fresh-receipt-check.json)

原始窗口此前用于检验另一种目录宽度算法。它来自独立业务，修补算法、基线和 1 MiB 预算从 Farcaster 冻结迁入。这个名单很小，完整名单的原始地址数据约为 5–7 KB，该业务不能代表大认证索引。

在仓库根目录运行 `.venv/bin/python -m screening.binding_workloads.independent_source`，可完全离线从既有链上原件重建并核验输入。[核验汇总](audit.json) · [采集转换代码](../../../screening/binding_workloads/independent_source.py) · [期初映射](initial.json.gz) · [按真实顺序的读写](events.jsonl.gz) · [期末映射](final.json.gz)

事件文件每行一个读或写，`b/txi/i` 给出顺序。读行 `i` 为已执行收款腿的零起始序号，`caller` 是 Disperse 合约，`payer` 是发起付款的交易地址，`expected` 保存此时黑名单位。写行 `i` 为 receipt logIndex，`writes` 保存唯一变更目标的地址及设置的位。初末映射中只保存值 1 的地址，其他地址取值为 0。
