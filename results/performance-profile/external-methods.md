# Farcaster 留出窗的四种额外对照

2024-02-09 02:01:17 至 2024-02-12 02:01:17 UTC。每个方法都用同一执行位置、同一顺序的 60,634 个读请求、60,865 个地址，逐键认证 FID 或地址缺席。25 个调用地址各自从空缓存开始，每个会话最多保留 1 MiB。14,246 组更新包括已提交变更及按执行次序的交易内暂态写和撤销。[输入核验](../../data/raw/farcaster-pickle-holdout/README.md)

| 实现 | 使用已有证据的方式 | 对照边界 |
|---|---|---|
| 标准独立点证 | 每个请求都获取上层目录证明和片内点证。同请求同片的键共享多重证明，跨请求保留 0 B | 同二叉树、同检查点。检验多花 CPU 换流量是否值得 |
| 同步缓存点证 | 按地址和已验证片根复用答案，缓存证明摘要，用短引用发送曾见地址 | 同树、同发布者、独立缓存加服务端镜像。检验相对普通证明缓存的收益 |
| V²FS 页缓存移植 | 客户端发送已缓存页的祖先摘要；匹配时共享整棵子树，失效时重取整页，合并证明认证后输出 | 同树。移植的是 ICDE 2024 §V-A 算法 5，粒度是既有 256 个分片；SGX、DCert、版本 Bloom Filter 及 SQL 文件访问另有成本和能力。详见[作者论文](https://xuc.me/file/paper/ICDE24.pdf)和[移植实现](../../screening/binding_workloads/v2cache.py) |
| py-trie 3.1.0 | 真实 HexaryTrie/RLP/Keccak 生成和验证节点；每个验证者缓存内容寻址节点，服务侧跟踪可省略的节点 | 同真值与执行位置，使用应用为相同地址→FID 映射另建的十六叉 MPT 根；单播缓存协议是本地适配。Optimism 的合约 storage/stateRoot 证明另有编码与锚定成本。[上游库](https://github.com/ApeWorX/py-trie) |

所有端点认证发布者对执行位置和根的 HMAC。每个协议都处理实际序列化的请求、响应和证明；这些字节排除 TCP/TLS 首部。缓存记账限于客户端跨请求保留的数据，认证时的临时缓冲和服务端镜像另计。页协议的单次查询先取检查点，再对需要的分片逐个交互，最后对有外部证明的请求取一份合并证明；同一根已验且能直接回答时，只计检查点往返和单向完成标记。RTT 是按依赖关系数的模型，未测真实公网。

[独立三遍汇总](external-summary.csv)和[逐查询链路投影](external-projection.csv)记录应用字节、两端查询 CPU、索引初始化及更新 CPU、每查询往返数、本地耗时 p50/p95/p99。每遍分位数使用经验分布的逆函数，汇总取各遍统计量的中位数。在同一查询上的本地时间加入经验的往返数和两向序列化时间得到链路估算，不包含排队、重传或 TLS。

另做五臂配对计时。三遍都在相同 CPython 3.14.3 进程内轮换冻结候选和四个对手。四个二叉树方法共享同一个索引对象，每个策略单独计一次建树和全部写入。MPT 每次写和撤销在其自身索引上执行，单独计建树及更新。两侧查询准备、证明生成、序列化和验证进入在线 CPU。原始日志保留各查询的端点时间、应用字节及往返数。配对差额按每遍候选减对手再取中位数。[五臂配对 CPU](external-paired-summary.csv)

## 配对结果

| 方法 | 双向应用 MB | 候选节省 | 在线 CPU 秒 | 建索引及写维护计入后总 CPU 秒 | 候选减对手的配对总 CPU 秒 |
|---|---:|---:|---:|---:|---:|
| 候选 | 19.635 | — | 7.712 | 36.944 | — |
| 同步缓存点证 | 24.808 | 20.851% | 5.776 | 35.007 | +1.931 |
| 标准独立点证 | 47.140 | 58.347% | 4.930 | 34.159 | +2.755 |
| V²FS 页缓存移植 | 919.944 | 97.866% | 68.163 | 97.394 | −60.450 |
| py-trie，独立 MPT 根 | 81.680 | 75.961% | 14.346 | 27.483 | +9.765 |

1 MB 为 1,000,000 B。所有列先算每遍对应量，再取三遍中位数。跨索引一行中，候选比 MPT 在线省 6.723 CPU 秒，但写入与撤销的维护多花 25.010 CPU 秒，本实验二叉树按受影响的整个分片重建，MPT 逐路径更新。相对 V²FS 移植的大幅差额来自页粒度和额外交互（30,269 个全页，净页数据 908,092,119 B，平均约 30,001 B/页），细粒度自适应自身的贡献需与同树同点证的最近简单规则比较。五臂配对三遍共 909,510 次查询，均已逐条回查独立批次记录，两向报文字节完全一致。CPU 数值取决于本机并发与 Python 实现，七臂和五臂各自在各自批次内做差。[配对汇总](external-paired-summary.csv) · [冻结方案与简单规则](../pickle-comparison/protocol.md)

复现命令从仓库根执行。第一组只需仓库原有 Python 环境；MPT 环境使用同版本 Python、trie 3.1.0、rlp 5.0.0、eth-hash 0.8.0 和 pycryptodome 3.24.1。

```sh
for rep in 0 1 2; do
  .venv/bin/python -m screening.binding_workloads.external_profile binary "$rep"
  work/external-mpt314/bin/python -m screening.binding_workloads.external_profile mpt "$rep"
  work/external-mpt314/bin/python -m screening.binding_workloads.external_profile paired "$rep"
done
.venv/bin/python -m screening.binding_workloads.external_profile summary
.venv/bin/python -m screening.binding_workloads.external_profile paired-summary
```
