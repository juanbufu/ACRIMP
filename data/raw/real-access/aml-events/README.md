# AML Roaster 对应 Ethereum 转账事件源

文件名的两个区块高度均含端点。每行是一笔主网链上事件，保留 chain_id、区块哈希／高度／时间戳、交易哈希、日志序号、代币地址、转出和转入地址、精确的十进制整数金额。时间以 UTC Unix 秒表示。

每个窗口按最多 20 个区块分段，按 Transfer(address,address,uint256) 的 topic0 从 dRPC 及另一个公开 RPC 服务读取**所有合约**的日志。第二服务采用 MEV Blocker，遇请求限流或响应体上限时，采用 Pocket、Tatum 或 Blast，或继续拆小区段。两个服务的日志按区块和 log index 排序，逐条比较区块号、区块哈希、交易哈希、交易序号、日志序号、合约、全部 topics 和 data，数据相同才写入。禁止重复位置、超出区块范围和 removed 日志。timestamp 从 RPC 提供的 blockTimestamp 读取。公开 RPC 的底层节点供应关系不明。

在一致的整段 Transfer 日志中，保留恰有三个 topics、两个地址为标准左侧填零编码、data 恰为 32 字节金额的事件。该规则精确标识 ERC20 Transfer 的事件布局，不能证明发出合约在其他操作上完整遵循 ERC20，也不覆盖 NFT、原生 ETH 与其他 Etherscan tokentx 特殊记录。

每个 .json 存放实际范围、服务端点、全部 Transfer topic 行数、符合上述编码的行数和内容校验。每个 .jsonl.gz 合并已核验的分片，支持标准 gzip 流读取。报告窗口、唯一还原的窗口、由报告内容约束的候选窗口并集，须结合 [访问清单](../aml-roaster/) 区分。候选并集文件用于逐一截取可能的精确窗口，严禁作为一次已观测到的更长实际请求。重叠的不同运行保留独立访问次数，若汇总唯一链上事件需按区块日志编号去重。

复跑本目录的 fetch.py，命令参数是相邻 aml-roaster 目录下的 manifest 文件名。benchmark.jsonl 为最近的 12 个完整运行，executions.jsonl 为较广稳定版本运行，narrow-bounds.jsonl 及 old-reported-window-sensitivity.jsonl 使用 fetch_from、fetch_to 的候选界并集。原始地址访问与查询范围取证见对应清单和代码。默认临时分片写入仓库 work/real-access-aml-events。

[逐清单审计汇总](source-summary.json)分别列出最近 12 窗、更广完整 24 窗、含混合与失败尝试在内可精确定位的 31 个 200 块区间、8 个长期分层样本候选界并集和 11 个窄界并集。组之间会重叠，行数只在各自组内按窗口出现次数累加。根目录运行 `python3 data/raw/real-access/aml-events/audit.py` 可以核对压缩文件摘要和按行完整解压的每片字节摘要。本目录还保留早期按历史报告里直接显示的两个区块界获取的文件；应优先使用最终报告所选的精确范围或候选并集。长 50,000 块回补在其他目录单独处理。
