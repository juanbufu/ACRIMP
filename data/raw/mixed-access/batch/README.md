# 一个业务的实际收款人合规查询

主网 Disperse.app 合约的同一入口 `disperseToken(address,address[],uint256[])`，限定其 token 为 Ethereum 原生 USDC，链 ID 为 1。以 2025 年 6 月 1 日原有的完整日交易分区作可行性预检，查到 3 笔收款人数分别为 12、6、20 的成功付款。随后固定整个 6、7、8 月，覆盖从区块 22,606,143 到 23,264,565，含首尾。历史 UTC 边界核对了首尾及相邻块。[区块边界](utc-boundaries.json) · [Disperse 协议及主网地址](https://disperse.app/disperse.pdf)

Disperse 从交易提交的地址数组逐个调 USDC transfer；在第一笔给收款人付款之前还需从付款人筹款。USDC transfer 对收款人读黑名单位，V2.2 把此位保存在地址余额槽的最高位。主轨迹只衡量给真实收款人做的这一项检查。每笔归并重复收款人，构成一次可由外部审计方验证的名单查询；EVM 实际按收款人逐项读槽，付款人/Disperse 自身另受检查。研究原型批量认证这组已经真实发生的读取，链上原业务本身没有向每笔付款发送该原型证明。此处属于黑名单成员查询；原任务先前的 AML 应用查询了一个交易窗口的全部转入事件。[Disperse 实现](https://github.com/banteg/disperse/blob/15fa895bf05478a95f8fe1af11746fae2551292e/brownie-disperse/contracts/Disperse.sol) · [USDC transfer 实现](https://github.com/circlefin/stablecoin-evm/blob/v2.2.0/contracts/v1/FiatTokenV1.sol) · [V2.2 黑名单读取](https://github.com/circlefin/stablecoin-evm/blob/v2.2.0/contracts/v2/FiatTokenV2_2.sol)

## 覆盖与交叉检查

- 从 Blockscout 按目标合约、入口和 UTC 时间枚举所有直接交易；对满页时段继续二分，直至无后页。92 天共 2,466 笔任意 ERC20 代币调用，81 笔失败。对每笔读取链上 calldata 再筛 USDC，最后得到 461 笔，按区块高及交易序号排序。范围只涵盖该合约收到的直接外部交易，未从代理、合约钱包等内部调用另构造样本。[逐项索引](all-direct-index.json.gz) · [461 组原始交易与回执](source-transactions-and-receipts.json.gz)
- 458 笔成功交易的每个 calldata 收款人及 6 位小数的整数金额，均与回执中的 USDC Transfer 逐项、逐序相同。另一路用完整区间的 USDC 入账事件枚举进入 Disperse 的筹款，按合约及函数过滤后的交易哈希集合和 458 笔完全相同。首日独立 AWS 全交易分区同样筛出对应 3 笔。[入账事件](inflow-index.json.gz) · [成功批次](queries.json)
- 三笔失败的 USDC 支付也核实真实读到的地址。两笔在向 Disperse 筹款时因额度或余额不足停止，未触及收款人。一笔有 44 位预定收款人，实际执行到第 33 位；从 callTracer 看到实际转账调用前缀，prestateTracer 中也找到 USDC 对这 33 个地址的槽 9 读痕。末笔转账最终回滚仍计入合规查询。主结果为 **459 个发生了合规读取的实际批次**，覆盖三个月 163 个不同付款地址。当天哈希与查询相应状态均可复查。[失败回放摘要](failed-read-coverage.json) · [失败调用树与实际存储槽](failed-execution-traces.json.gz) · [主轨迹](queries-attempted.json)

## 大小交替

原始收款调用共 8,614 次，按每笔去重后有 8,500 个查询地址（含跨笔重复），q 从 1 到 1,286。279 批 q≤8，7 批 q≥128，173 批在中间。在 q≤8 和 q>8 间切换 185 次；8 对相邻批次直接从 q≤8 到 q≥128 或反向，其中连续三笔的 q 为 **1、1,286、4**。1,286 地址这笔的实际 USDC 转账合计 12,499.999874，每个收款金额均大于零。[1 地址付款](https://etherscan.io/tx/0xaaccc37230881495f1345f21e5c16df7d9da27023733332fa1c6e31eaea8a0d8) · [1,286 地址付款](https://etherscan.io/tx/0x9079946d6d45eca6614ce8b24251a04e3f1c72d7912c460c5a79ad14296c9f15) · [4 地址付款](https://etherscan.io/tx/0x7fd699f4bba69293169c6efe964b2cf9911667f9dc25569be0f515a44d925a65)

以笔数最多为预先独立于证明成本的选取规则，单个付款地址 0x98f06d16ecc6bd56aa6b06929bb5cf94c0d0cff2 共 32 笔，q 从 1 到 29，在 q≤8 与 q>8 间切换 12 次。笔数第二多的付款人 26 笔均只付给一个地址。最大批量交易的付款人在整个窗口只有两次付款，实际 q 为 2、1,286。因而应用级、单付款人级均有真实的大小交替，同时客户端缓存是否跨付款人共享应作为单独实验设定。

在本目录运行 `python3 acquire.py` 重新核对地址、函数、原始付款与完整成功回执。运行 `uv run --no-project --with pycryptodome --python 3.13 python failures.py` 补充真实失败读取前缀，生成主轨迹。缓存保存在仓库的 work/mixed-batch/，结果在本目录。名单承诺及版本来自[同期间的 USDC 黑名单更新](../rpc/usdc/README.md)。
