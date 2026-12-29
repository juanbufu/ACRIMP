# 迁移后首 72 小时的日常访问

固定 OP 主网 IdRegistry 合约 `0x00000000fc6c5f01fc30151999387bb99a9f489b`，区块 111905050 至 112034649，均含。起点是解暂停后的第一个区块。按区块时间范围为 2023-11-08 02:01:17 UTC 至 11-11 02:01:17 UTC（右开），其中仍有合约设置的迁移宽限期。此窗口没有迁移批处理方法执行。本表是上链交易执行中发生的身份查询，公开源不含链下浏览器或钱包发起的 HTTP 访问记录。

|合约方法|次数|查询语义|
|---|---:|---|
|公开读取 idOf|1,129|单地址，逐项比对返回值|
|验证签名 verifyFidSignature|569|读取待验地址的 FID；这 569 帧均返回真，逐项核对签名实参中的 FID|
|注册|274|先验空，再写入 FID|
|普通换绑|6|顺序读旧、新地址，再写入新址并清空旧址|
|恢复成功|10|顺序读旧、新地址，再更新，Recover/Transfer 两条日志共用一次换绑|
|恢复签名失败|16|已执行两条读；失败后没有写入|
|更改恢复地址|8|先读托管人的 FID，仅变更恢复权限；身份绑定表不写入|

2,054 个目的地为登记合约的调用帧，另 42 帧只取签名辅助数据（TRANSFER_TYPEHASH、nonces、hashTypedDataV4 各 14 次）。留下 2,012 个可验证查询请求，来自 659 笔真实交易。1,980 个请求各查一地址，32 个各查两地址；2,044 个查项中 1,738 个命中、306 个为空，覆盖 485 个地址。总计 290 帧修改身份绑定。窗口初态有 193,791 个已绑定地址，末态 194,065 个。没有从批大小、交易签名人、日志出现频率推测请求分布。

## 来源与时点

[公开 SQD Portal](https://portal.sqd.dev/datasets/optimism-mainnet/stream) 按目的合约过滤 call frames，包括 staticcall 和失败调用。[获取脚本](fetch_call_census.py) 逐游标完整走过冻结区间，保留区块、交易状态、调用路径、calldata、返回值和出错标识。[原始帧](call-census.jsonl.gz) 与 [OP 官方 RPC](https://mainnet.optimism.io) 独立取得的 [308 条登记合约日志](trace-logs.json.gz) 按交易逐项核对。每笔成功的写方法都有对应日志，区块、交易序、地址和 FID 全部核对，末尾没有未消耗日志。日志序号可能因同笔交易中其他合约发出的日志而不连续。失败调用均返回 InvalidSignature()，其余成功帧均未观察到祖先回滚导致的写入丢弃。

回放以区块、交易序号、调用帧路径字典序排序；确认本窗口没有连续调用路径之间的登记合约嵌套。每个登记帧相邻两条 guard 之间没有 idOf 写入，所以将其作为保持原顺序的单个双地址请求。读前真值从[完整初态](initial.json.gz)开始推进，阳性 getter 与阴性 getter 均对照原始输出；索引根是针对该执行时点的实验索引根。回调顺序或状态语义发生变化时不能直接复用这个解码器，其断言会拒绝未覆盖的分支。

例如，FID 20943 的恢复调用先验证旧址状态和新址未占用。随后同笔交易相邻的第 1、2 号登记日志依次记录 Recover、Transfer。回放只提交一次身份状态变化。[实际恢复](https://optimism.blockscout.com/tx/0x29173f98c5bb1254e66c9a2bfc1fbb40ec6b0ba33550f6a772f33eda42ea9ad9) · [部署版本合约源码](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/IdRegistry.sol#L304-L323)

## 复核与字段

在仓库根目录执行 `python3 data/raw/farcaster-daily/trace_replay.py` 可离线从两套原件和初始化表重建[回放输入](trace.jsonl.gz)及[计数审计](trace-audit.json)。重新取链数据用 `trace_fetch.py` 和 `fetch_call_census.py`。文件中每行保存块号 b、UNIX 时间 ts、交易哈希 tx、交易位置 txi、帧序 i、调用路径 path、方法 kind、查询地址数组 q、读前结果 expected、写序列 writes 及原始 log_indices。expected 与 writes 是服务端真值和核验材料；在线策略不能预读未来记录，也不能把未取得的事件当免费客户端信息。

另外通过 OP 官方归档 RPC，在父区块末（111905049）与试验末区块（112034649）实读全部 485 个涉查地址的 idOf。使用 Multicall3 分批发起 eth_call，返回的 970 个值与还原状态逐值一致。这批主动读取只用于核实，不计为历史客户访问或协议流量。[两端全部读数](trace-endpoints.json.gz) · [核对脚本](trace_endpoints.py)
