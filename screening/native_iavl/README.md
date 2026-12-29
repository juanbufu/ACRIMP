<a id="en"></a>

# Native IAVL / ICS-23 replay

[简体中文](#zh)

Runner interface: build with `go build -o <binary> .`, run as
`<binary> -input <inputs.tsv> -ledger <queries.csv> > summary.json`.
Summary fields include queries, key_reads, write_groups, request_B, reply_B, bytes, total_ns, init_ns, updates_ns, query_ns, peak_client_B, answer_digest, root_digest, initial_root, final_root, exact_hits, op_refs. Per-query ledger fields include index, position, day, request_B, reply_B. Fixed daily resets with day = (block - 112034650)/43200, 1 MiB per caller; equivalent trusted evaluation coordinate, index-specific root.

The server builds the in-memory native IAVL tree (v1.3.6; fast storage disabled; 10,000-node server cache), commits the initial state and each write group, and calls the committed immutable view's GetProof. Membership and neighbor-based non-membership witnesses are reconstructed on the client and checked by the pinned ICS-23 Go verifier (v0.10.0). Ordered updates include zero-valued deletions. Zero is not a stored value. The publisher authenticates the 12-byte position and 32-byte IAVL root with the same 32-byte benchmark HMAC envelope as the cached JMT implementation, under a distinct index domain. Roots need not match other indexes.

This is a project-supplied transport, not the stock protobuf message size. Independent sender/receiver caches have 4,032 direct-mapped answer slots and 12,224 inner-operation slots, allocated in 4,096-byte pages. The cap charges both entry types, flags, page directories and a 4,096-byte fixed session allowance; it excludes transient request/verification buffers and the sender mirror. Same-root exact hits cost one reply byte per key after the header. Cached keys can be named using two-byte slots and a request bitmap. A whole cached inner operation costs two bytes; if only its 32-byte sibling digest matches, the sender sends a digest reference and new path metadata. Otherwise it transmits the digest literally. Both paths of an absence proof share the dictionary. IAVL-specific fixed hash and separator fields are reconstructed; the remaining variable-length metadata and answers are transmitted. On any invalid frame the run aborts, discarding the session; only cryptographically verified answers (or exact same-root prior answers) are returned.

Whole-trace process CPU sums initialization; authenticated-index updates including native version commits; and query processing, including daily client/sender reset, request encoding, proof generation, serialization, both endpoints, authentication and verification. Ledger output, TSV parsing, and answer-oracle audit are excluded. Only the response bytes are called proof-bearing; reported traffic counts both directions. This is a replay of a trusted derived index, not a production Cosmos RPC trace or a Cosmos consensus proof.

<a id="zh"></a>

## 原生 IAVL / ICS-23 回放

[English](#en)

在本目录编译并运行：

```sh
go build -o <binary> .
<binary> -input <inputs.tsv> -ledger <queries.csv> > summary.json
```

尖括号表示替换为实际路径。程序按区块计算回放日，每日清空缓存，每个调用方限额 1 MiB。每笔账本记录序号、位置、回放日和请求／回复字节；汇总还记录读写数、建树／更新／查询 CPU、缓存峰值、答案和根摘要、精确命中和操作引用数。

服务端使用内存 IAVL v1.3.6（关闭 fast storage；服务端缓存 10,000 个节点），提交初态及每组写入。值为零表示删除。服务端对已提交版本调用 GetProof，客户端重建成员或相邻记录的缺席证明，用 ICS-23 Go v0.10.0 核验。发布者以独立索引域为 12 字节执行位置和 32 字节根生成 32 字节 HMAC；不同索引的根无需相同。

传输格式由项目实现。收发两端各自维护直接映射缓存：4,032 个答案槽和 12,224 个内部操作槽，按 4,096 字节页分配。限额计入槽、标志、页目录和每会话 4,096 字节固定开销，不含服务端镜像和临时验证缓冲区。同根精确命中在报头后每键用一个回复字节；已知键可用两字节槽号和请求位图表示。引用整个已缓存操作用两字节；若仅兄弟摘要匹配，则传引用及新的路径元数据，否则直接传摘要。缺席证明的两条路径共享字典。固定字段由本地重建，可变元数据与答案随包发送。验证失败则终止回放并丢弃会话。

全轨迹 CPU 包括初始化、版本提交和认证索引更新，以及两端会话清空、编码、生成证明和验证；不含 TSV 解析、账本输出及预期答案核对。流量统计请求和回复，只有回复携带证明。这里验证受信派生目录，并未测量生产 Cosmos RPC 或共识证明。
