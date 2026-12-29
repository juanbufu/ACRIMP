# Farcaster IdRegistry 全部实际映射读取

本目录覆盖 OP 主网 IdRegistry 从块 112034650 到 115922649 的连续 90 天，2023-11-11 02:01:17 至 2024-02-09 02:01:17 UTC（右界不含）。窗口紧接原先 72 小时样本。样本单位为进入登记合约的调用帧。只重建执行时真实访问的 idOf 键。链外 RPC 的 eth_call 历史访问不包含在该统计中。

**覆盖。** 90 个完整日的原始帧按连续区块游标下载并保留在 days/。每次查询同时返回相关事务的状态、块号、哈希、时间、调用路径、输入、返回或错误。终止游标必须到达当天末块。独立的 72 小时抓取使用 5,000 块分段；两次拿到的前三天原始帧及解码后的每一行均相同。[SQD Portal](https://portal.sqd.dev/datasets/optimism-mainnet/stream) · [覆盖脚本](long_calls.py) · [完整 90 天的合约事件及状态复核](../farcaster-full/coverage.json)

**验真。** 初态 194,065 项，末态 326,989 项。共有 588,623 个合约帧，154,255 笔发生映射查询的交易，577,552 个查询；其中 571,726 个单键、5,826 个双键，合计 583,378 键次。逐帧核对了 290,358 个 idOf 返回值和 146,799 个有效签名响应。138,419 组提交写的块号、交易哈希、键值及顺序全部与官方 RPC 事件产生的状态更新相同。独立期末校验覆盖 332,091 个账户（全体期末有效成员与发生过写入的已删除键）。[查询审计](long-audit.json) · [期末验证](../farcaster-full/endpoint-audit.json)

**回滚与嵌套。** 拒绝把失败帧简单计作零读取。按部署版本的 guard 顺序区分提前拒绝和签名后拒绝。22 个 out-of-gas 的 recover 调用按归档 opcode 审计，定位到相应调用深度内的 44 个 idOf SLOAD 及其返回值。81 笔外层回滚交易内部有资产登记或转移步骤曾成功执行，依照独立 callTracer 的失败祖先恢复原状态。共有 346 组暂态更新、640 个暂态键写、640 个相应逆写。两处 transfer 回调又查 idOf，先验父帧两键，再验回调内的键，最后才提交外层转移。每日日志保留初始序列与实际返回点。[部署合约源码](https://github.com/farcasterxyz/contracts/blob/98945092577e4bce9dcdfd0b961b12c41db326ce/src/IdRegistry.sol) · [部署合约 ABI 来源](https://optimism.blockscout.com/api/v2/smart-contracts/0x00000000fc6c5f01fc30151999387bb99a9f489b) · [错误分支与回滚处理](extended_decode.py) · [22 个耗尽 gas 帧](oog/) · [81 笔交易的失败祖先记录](rollback/)

**读取方式。** 每个 decoded/NN-reads.jsonl.gz 文件内按 (b, txi, i) 排序，一行代表一个确实被读取的单或双地址请求。先查询 q 并核对 expected，再按顺序应用非空 writes（已提交）、tentative（事务内部暂态）及 undo（离开回滚分支）。当 write_on_return_of 存在，表示此处提交外层函数位于该路径的写操作。只需要最终已提交状态时可以忽略成对的暂态/逆写；核对真实读前值时必须执行两者。保存的 decoded/NN-audit.json 逐日报告方法计数、错误和直接核验。源数据、组织方式、同一更新历史和带宽实验可以分别重复验证。

从项目根复现，先准备 data/raw/farcaster-full/ 中的完整事件序列，再运行下列脚本。

```sh
python3 data/raw/farcaster-full-reads/long_calls.py
python3 data/raw/farcaster-full-reads/decode_long.py
python3 data/raw/farcaster-full-reads/decode_long.py --verify
```

前 72 小时的独立样本可通过同目录 collect.py 依次运行 calls、logs、decode、endpoints 阶段。全部 615 个被查询的地址，在开始和结束边界的 1,230 个归档 eth_call 结果均匹配。[边界检查](trace-endpoints.json.gz) · [72 小时样本统计](trace-audit.json)
