# 独立的公开查询与修订记录

**Uniswap Labs 收费名单。** 完整枚举 DefiLlama dimension-adapters 第 4162 号 PR 的 178 条公开评论。其中 5 条为 uniswap-lab.ts 的运行输出，每条都打印查询窗口和非零的 Ethereum 收费总额。运行代码取这一窗口内、收款地址属于三地址账本的全部 USDC Transfer，然后把金额汇总。PR 中 14 个提交的 Ethereum 名单完全一致，均用相同的入账检索。2024-02-19 的主线提交保留了名单从两个收款地址增加到三个的修订。5 个实测窗口内这份名单没有进一步变化。这里计一次逻辑查询，底层会把名单拆为多个 RPC 请求并可能重试。[PR 与运行输出](https://github.com/DefiLlama/dimension-adapters/pull/4162#issuecomment-3252984147) · [加入第三个收款地址](https://github.com/DefiLlama/dimension-adapters/commit/4c1d2a14e) · [已核源码](https://github.com/DefiLlama/dimension-adapters/blob/ead5ebf72234b79e5a3c0ba19e5ee6d8287fe2e0/fees/uniswap-lab.ts)

[查询表](uniswap-queries.csv) 给出五个真实时间窗口、币种、完整收款名单、打印的美元费用和每次独立来源。SDK 将调用处打印的两个 Unix 时刻各减 1 秒再查区块。SDK 5.0.161 允许至多 5 分钟或 10 个区块的搜索终止判据，CI 没有发布当时执行的精确区块号。金额经 USDC 的美元价格换算，CI 将结果取整为千美元的两位数，原始验证优先使用 Transfer 结果。日期相近的重跑有部分窗口重叠。可识别观察总体为这个 PR 所有匹配的 CI 报告。另查 DefiLlama 的生产汇总 API，2025 年 9 月的 30 个自然日都有 Ethereum 的非零收费产出。每天结果无法恢复全部生产请求、重跑次数或个人访问，故没有将 30 加进 5 次的访问分母。[SDK 源文件](https://unpkg.com/@defillama/sdk@5.0.161/build/util/blocks.js) · [公开生产序列](https://api.llama.fi/summary/fees/uniswap-labs?dataType=dailyFees)

**EQTY DAO 独立生产监控。** 封闭区间 2026-10-01 至 10-31 UTC，GitHub Actions 工作流有 147 次真实调度成功记录，每个执行的 head SHA 都与该运行起止时间内的快照提交的唯一父 SHA 匹配。147 份 Ethereum 快照独立读回，生成时刻各异，名单均为相同的单一国库地址，返回的 16 条交易及内容也完全相同。该月零次名单修订、零次所得列表内容变化。现有代码的全部四次修改均在 2026 年 1 月。每次成功生成均会实际发起一个 Ethereum USDT 转账检索。仓库按地址同时查入账和出账、按时间倒序最多 25 笔。可用它测量这个实际服务中 q=1 的访问占比（147/147），其语义与按区块窗的入账查全不同，故单列。[工作流](https://github.com/eqty-dao/treasury/actions/workflows/refresh.yml) · [固定地址及检索代码](https://github.com/eqty-dao/treasury/blob/7bd9efdee158826045de83425ba3f902a8bf354e/scripts/fetch_onchain.js) · [一次具体运行](https://github.com/eqty-dao/treasury/actions/runs/41244469605)

[EQTY 访问表](eqty-schedule.csv) · [逐个快照读回清单](eqty-snapshot-index.csv) · [公有数据校验与表生成器](../../../../queryscreen/public_monitor_access.py)。仓库根目录运行 `python3 -m queryscreen.public_monitor_access` 会从保留的原始响应重新生成两个访问表。

The five rows in `uniswap-access.json` use the same fields as the DeBank fixture. `source_commit` is the audited PR head, a reference implementation shared semantically by all fourteen candidate PR revisions. Original CI checkout SHAs were absent from comments and archived check receipts. `uniswap-fallback-times.json` contains all ten raw replies from the official DefiLlama coins time-to-block fallback, queried at each printed endpoint minus one second as in the harness. Original selected block heights were absent from the CI results.

### AML Roaster 旧版本的运行日志

取 2026-10-22 至 10-28 UTC、紧邻首份带 attempted 字段报告的完整七个日历日，枚举该扫描工作流的全部 48 个运行（含手动触发与取消），每个均取回日志。以 checkout 步骤实际打印的 SHA 读取程序及起始游标，并按 Checking 行所印标签、地址前缀、起始索引交叉核实完整地址。按当时程序取 per-address 区间，对照所有 CATCHUP/BACKFILL 行。这里的“已返回”计数要求下一地址开始、取数后 DATA 行或全程完成，三者任一作证。对中途取消只报可证下界；重试、ETH 及钱包画像不另计。旧版代码把 API 错误折成空数组，零 findings 是零告警（其中一次有三条 transfer），故不能据此判定链上空集或后端完整。[扫描代码](https://github.com/hash02/aml-roaster/blob/4b97bf79760cc2bcddbb62d71b30981a4c02138f/roaster.py)

11 个有终止扫描输出的任务共 71 次地址级 token fetch 返回；其中 7 个工作流成功，2 个失败，2 个取消，后两类均在扫描阶段结束后才终止。扫描完成时 q 为 1、4、6、8 的次数为 1、2、1、7。五次为同一 50,000 块回填窗、四次为 200 块窗，另两次分别用一个 50,000 块窗及七个 200 块窗。五万块回填包含后端返回 1,000 条的情形，不能作为链上结果完备性的证据。其余 37 个取消任务均有日志但可能只刷出一部分：9 个看见 4 个地址、28 个看见 6 个，精确批大小不纳入分母。[48 个运行及地址范围](aml-actions/executions.jsonl) · [原始日志相关行](aml-actions/evidence.jsonl) · [完整运行清单](aml-actions/run-index.tsv) · [统计](aml-actions/summary.json)

完整日志在还可下载时用 `gh run view ID --repo hash02/aml-roaster --log` 取回。生成器 `python3 -m queryscreen.public_monitor_aml REPO STAGING` 读取历史 Git checkout、STAGING 的 `aml-runs-week.tsv` 及 `aml-week-logs/ID.log`，重新生成各运行的地址/区间及控制台原始证据行。[200 块零告警](https://github.com/hash02/aml-roaster/actions/runs/40602416540) · [50,000 块 q=1](https://github.com/hash02/aml-roaster/actions/runs/40574607797)
