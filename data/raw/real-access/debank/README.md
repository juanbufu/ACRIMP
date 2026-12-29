# DeBank Cloud 的真实 Ethereum 入账名单与查询回执

本目录记录 DefiLlama 在公开 CI 上确实执行过的 DeBank Cloud 费用查询。统计单位是 Ethereum 稳定币存款这一次逻辑查询。它用 ERC-20 Transfer 的收款地址和代币过滤全部匹配事件，然后汇总金额。机器人报告中的 Ethereum 美元数是整个适配器结果；新版另有查询不限代币的交换费钱包，所以这个美元数不等于存款事件数。

| 有 Ethereum 数值的执行回执 | 机器显示的开始与结束时间（UTC） | 逻辑收款名单 | 代币 |
|---|---|---:|---|
| [2025 年 7 月执行](https://github.com/DefiLlama/dimension-adapters/pull/3859#issuecomment-3129914850) | 07-27 18:47:06 至 07-28 18:47:06 | 1 | USDC |
| [2026 年 6 月名单迁移](https://github.com/DefiLlama/dimension-adapters/pull/7405#issuecomment-4609816185) | 06-02 04:18:27 至 06-03 04:18:27 | 2 | USDC、USDT |
| [2026 年 6 月增加分类标签](https://github.com/DefiLlama/dimension-adapters/pull/7406#issuecomment-4609883695) | 06-02 04:30:45 至 06-03 04:30:45 | 2 | USDC、USDT |

名单从唯一旧的收款钱包变为「旧钱包＋新的 Ethereum 存款金库」。两个 6 月窗口大幅重叠。名单、代币、PR 版本、回执 URL、时间和重建块范围都在 [access.json](access.json) 中。还有一次跨链运行因 BSC 的 RPC 限流失败；有 Ethereum 启动痕迹，未报告 Ethereum 结果，单列在 [attempts.json](attempts.json)。存款分支计 3 次成功或 4 次尝试。均落在 1–2 个地址。新版本的索引服务失败后会逐一为两个地址查日志，所以单个底层过滤器只有一个收款地址。两者为不同统计单位。

在 GitHub Issues 搜索已归档的查询为 `repo:DefiLlama/dimension-adapters "The debank-cloud.ts adapter exports" in:comments`，共返回上述 3 个 PR。已经核对各 PR 的全部 23、2、3 条评论。另检查文件提交历史及更宽的搜索。GitHub 搜索只覆盖仍可查询且采用该输出格式的评论。每个 PR 产生的发布前测试及重试有选择偏差。这些回执不能估算所有 DeBank、DefiLlama 或 Ethereum 生产用户的访问比例。[可复核的原始检索](search.json)

**窗口重建。** 两版适配器的 runAdapter.ts 均把打印起止时间各减 1 秒，调用 getBlock，再将闭区间交给 getEventLogs。历史代码首先调用 SDK 近似找块（5 分钟容差、可允许 10 块的跨度），失败时调用 coins.llama.fi/block。回执没有打印每个 eth_getLogs 的区块端点。复现时取同一官方回退服务对历史时间的响应（block-*.json）；这些是重建边界，不能证明与原始 CI 毫无块级偏差。[旧适配器](https://github.com/DefiLlama/dimension-adapters/blob/3f54eca9b2e8b82156261f532e7572236bcfa7a3/fees/debank-cloud.ts) · [旧存款 helper](https://github.com/DefiLlama/dimension-adapters/blob/3f54eca9b2e8b82156261f532e7572236bcfa7a3/helpers/coinbase-commerce.ts) · [名单更新](https://github.com/DefiLlama/dimension-adapters/pull/7405) · [新版取数代码](https://github.com/DefiLlama/dimension-adapters/blob/f164652055df41e19d9cb28f4cfa32ba2a739044/helpers/token.ts) · [时间范围映射](https://github.com/DefiLlama/dimension-adapters/blob/f164652055df41e19d9cb28f4cfa32ba2a739044/adapters/utils/runAdapter.ts)

**生产侧旁证。** 免费官方接口给出 2023-01-02 至 2026-11-05 的 1,404 个 Ethereum 日费用点，见 [published-daily-ethereum.csv](published-daily-ethereum.csv)。这些是已发布结果，可回填和修订。单日点没有 RPC 请求次数、运行版本、用户会话或重试记录，且 6 月起同时包含存款与交换费用。不得把 1,404 个日值加入访问分母。官方分标签数据接口单列 API Plan，即使取得标签，也只证明发布了一个度量值。[公开生产出口](https://api.llama.fi/summary/fees/debank-cloud?dataType=dailyFees) · [官方 API 文档](https://api-docs.defillama.com/)

仓库根目录运行 `python3 -m queryscreen.real_debank`，从已归档的回执和版本复算访问清单、生产旁证表。首次缺少区块 API 回执时会请求官方端点。
