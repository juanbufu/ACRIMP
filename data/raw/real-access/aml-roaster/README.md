# AML Roaster 的真实扫描历史

上游定时获取主网观察地址的 ETH 和 ERC-20 交易。ERC-20 源 API 为每个地址独立调用 tokentx，扫描程序将同一运行的地址合并处理。这里按应用层的整次扫描计一次，另保留 RPC 级每地址一次的口径。名单会随源码提交更新，轮转扫描的批次还会随运行游标变化。真实查询先从所有 ERC-20 的地址相关记录取数，再过滤已关注的发送方、打规则；本次逐包回放查询所有合约的规范 Transfer 入账事件；三个稳定币的入账子集仅用于取得不同收款地址数的保守下界。[原应用与固定版本](https://github.com/hash02/aml-roaster/tree/8a59b903c21d24a896bb604c74ae618c52a5fec7) · [源代码](https://github.com/hash02/aml-roaster/blob/8a59b903c21d24a896bb604c74ae618c52a5fec7/roaster.py)

在固定主分支上找到 954 份公开报告。history.jsonl 逐报告映射到原始发布 commit 及当时执行代码。450 份早期报告的 finding 证明扫描函数跨过了“取不到区块高度则直接返回”的分支，并执行了按全部 10 个真实名单地址调用 tokentx 的无条件循环。38 份有可核对的实际进度游标或具体 attempted 计数。合计 488 个可证尝试批次，450×10、36×8、1×5、1×3。≤8 为 7.79%，≤128 为 100%。446 份标题可能由没有取得实际 head 的早退路径生成，14 份代码缺少目标 ERC-20 扫描，5 份缺原始自动提交，1 份缺可验证游标。未发布报告的执行不在这个分母。该分布反映此项目公开执行记录及其批大小上限；更严格的逐地址成功另报。

10 月 29 日至 11 月 5 日的 24 份较新报告明确标记 8/8 地址完成、0 fetch failures。executions.jsonl 的地址来自运行前有序主名单和轮转下标，并与原始提交前后逐地址游标变化严格相符。benchmark.jsonl 是预定的最近 12 次实际共用 200 块窗口且互不重叠的子集。[示例运行报告](https://github.com/hash02/aml-roaster/blob/8a59b903c21d24a896bb604c74ae618c52a5fec7/reports/report_2026-11-05_1419.md) · [对应持久化游标](https://github.com/hash02/aml-roaster/blob/8a59b903c21d24a896bb604c74ae618c52a5fec7/reports/scan_state.json)

早期代码在主函数读取一次高度生成展示标题，在扫描函数另读高度发实际请求。旧 Actions 日志样本已过期，API 返回 HTTP 410。bounds.py 按200块原查询的真实 finding 收缩第二个 head 的可行区间：窗口的真实末块至少为所有出现的 finding 块号最大值，至多为最小值加199；候选如属只扫最后五块的高额转账分支，再将上界收紧为其块号加4。450 份均可形成约束（其中首份使用旧格式 `**Block Range:**`），11 份有最多5个可行末块，1 份只有唯一真实窗口。old-reported-window-sensitivity.jsonl 按450个旧批次的八分位中心等距选八个，各窗口的候选并集已给出；report_bounds 仅作参考，不能代替实际窗口。[旧版两次读取高度与五块规则](https://github.com/hash02/aml-roaster/blob/c584186f0f0aad6d164d3f54b2fc2fe756d7e97f/roaster.py) · [轮转批次版本](https://github.com/hash02/aml-roaster/commit/60d56110932522b9a82eb91a496e84db61abb4ef)

取 fixed HEAD 的完整 Git 历史，在仓库根按顺序运行 recover.py、history.py、bounds.py，唯一参数为该上游 checkout 的路径。master-updates.json 保存源码定义中名单成员或顺序实际变化的版本。生成文件包含公开观察地址、真实区块、代码和运行索引，不包含 API 凭据。
