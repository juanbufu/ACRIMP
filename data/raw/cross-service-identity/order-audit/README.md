# UBI 在同一笔交易内查询刚生效的 PoH 资格

冻结的两个区块窗口分别为 [13,400,000, 13,420,000) 及 [13,420,000, 13,600,000)。从主数据的成功 UBI 查询里，找出同笔交易内 PoH 注册合约也出现存储变化的所有调用，再用第二次定向 SQD 提取独立核对有序调用路径。两个窗口各 5 和 492 笔，497 笔全部符合以下顺序。

1. TransactionBatcher.batchSend 的第一个子调用 [0] 对 PoH 执行 executeRequest(地址)。它成功返回。已验证源码中，批准注册的分支把 registered 设为 true 并把 submissionTime 设为当前时间。
2. 同一批次的第二个子调用 [1] 对 UBI 代理执行 startAccruing(同一地址)。代理委托实现合约，后者在 [1,0,0] 查询 PoH.isRegistered(同一地址) 并得到 true。
3. 使用完整钱包地址和存储槽 9 计算映射槽位，逐笔核对 registered 字节由 0 变为 1。TransactionBatcher 按数组顺序调用，且会忽略子调用的失败；逐案检查状态、调用返回与存储变化后，才能把本次写入放到本次读取之前。

[实例交易](https://etherscan.io/tx/0x7824c2149975a3f7cf9fa2f04f1d95ca9b88edeaa5fe30107bc0a497bc574cb6)位于区块 13,420,075 的第 205 号交易（零起始）。497 条见 [transactions.jsonl.gz](transactions.jsonl.gz)。两个窗口包含的其他事务按主回放的纳入规则处理，本核验只回答有读写重合时的先后顺序。

[审计脚本](audit.py)在默认模式下从本目录归档的 40 个 SQD 原始 JSONL 响应区间及上层两个冻结窗口重建[核验汇总](summary.json)。在本目录运行：

    uv run --no-project --with 'eth-hash[pycryptodome]' python audit.py

使用 --capture 可补取缺失分片和历史运行时代码。contracts 目录保存了获取的 Blockscout 源码响应及两个边界区块的链上运行时代码。本次将 Blockscout 列出的部署字节码逐字节与历史运行时代码核对；三个源记录均标为 is_verified=true、is_fully_verified=false。该检查能建立部署代码身份。未独立重新编译源码，也没有验证编译元数据完全相同。交易先后关系另由实际发生的调用树、目标钱包、返回值及存储槽重建。

[PoH 源码记录](https://eth.blockscout.com/api/v2/smart-contracts/0xc5e9ddebb09cd64dfacab4011a0d5cedaf7c9bdb) · [UBI 实现源码记录](https://eth.blockscout.com/api/v2/smart-contracts/0x45574741ce337505359cca0d80fa810f49158793) · [批处理合约源码记录](https://eth.blockscout.com/api/v2/smart-contracts/0x82458d1c812d7c930bb3229c9e159cbabd9aa8cb)
