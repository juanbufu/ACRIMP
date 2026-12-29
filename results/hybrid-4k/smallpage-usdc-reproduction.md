# USDC 在 4 KiB 页布局上的复现与核对

同一批 20,354 次 USDC 名单读取、126 组写入，按直接调用方共享一个会话，或按付款人建立 137 个独立会话。两种划分均按原交易内位置执行。每种方法每会话各有 1 MiB 持久认证状态预算。全部十二种方法都使用同一事件时刻、同一认证根和相同应答真值。每片由地址高 8 位标识，片内再按 4 位分到 16 页，合计 4,096 页。每物理页容量 4,096 B。该稀疏名单在此布局最大物理页实际占用仅 45 B（含长度头）；三种页对照分别实测整页传输、去填充传输，以及传输和缓存都去填充。结果适用于这种具体的数据分布和页布局。

两个整表验证器共享完全相同的协议、签名检查、快照和增量消息。一次整表同步后，根未变化只验证位置和检查点。发生变化时，第一版从完整有序地址名单重算 4,096 个页的承诺并折叠到根，第二版复用原 256 个逻辑分片客户端的地址元组和各片已验证子根，只重算受影响分片的 16 页，再由 256 个分片子根得到总根。接收首份快照时两版都完整验根。第二版在每次接受后按实际 CPython 对象尺寸核对持久状态，实值不超过原入场上界 65,536 + 64 × 成员数，加路由开销也在 1 MiB 内。持续保存的状态和单次验证的临时工作内存分别对待。

每条输出都和 USDC 原始事件回放的当前真值比较。初末根独立用完整整表和页索引各建一次。最终名单还与已冻结的独立最终快照核对。每套实现均有六个完整回放（三个重复 × 两种会话）及逐请求原始表。两版的 12 种方法在每个请求上的请求与回复长度、往返、页载荷、取页和路由统计一致，源输入及每次读取的认证根和查询结果摘要一致。另将四种会进入整表模式的策略共 158,826 份实际整表消息逐字节交给两个验证器同步验证，并检查每次查到的值与两种会话的累计字节。测试还向客户端注入认证根不匹配的增量、错误快照、伪造沿用和重复键，拒绝后确认原缓存仍可用。[实际双验证记录](smallpage-cached-wire-audit.csv)

| 会话及核验实现 | 组合策略 CPU s | 固定整表 CPU s | 组合减整表，逐遍配对中位数 ms |
|---|---:|---:|---:|
| 直接调用方，重折叠 4,096 页 | 0.2133 | 0.1643 | +48.3 |
| 直接调用方，缓存 256 个子根 | 0.2092 | 0.1560 | +52.8 |
| 按付款人，重折叠 4,096 页 | 0.6308 | 0.7285 | −94.9 |
| 按付款人，缓存 256 个子根 | 0.4740 | 0.4443 | +29.9 |

表中整段 CPU 包含建索引、写维护、会话初始化、协议决策、编码、验证和缓存管理；PICKLE 还计入共享订阅与修补。重复轮数用于观察本机计时波动。相同编号的配对内轮换方法执行顺序。两套实现分别启动，其原始 CPU 差值也包含当时的运行环境波动。同一算法在两套实现上流量相等。缓存子根使固定整表在付款人划分下的 CPU 优势显现，结论应保留“组合省 0.887% 流量，但多花 29.9 ms 整段 CPU”。[完整折叠结果](smallpage-usdc-summary.csv) · [缓存子根结果](smallpage-cached-summary.csv) · [各方法敏感性](smallpage-cached-sensitivity.csv)

从项目根目录执行。训练和新采集均无需重复，运行器读取已冻结的 USDC 轨迹。

```sh
for rep in 0 1 2; do
  .venv/bin/python -m screening.binding_workloads.smallpage_usdc run "$rep" &
done
wait
.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary

for rep in 0 1 2; do
  .venv/bin/python -m screening.binding_workloads.smallpage_usdc run "$rep" --cached &
done
wait
.venv/bin/python -m screening.binding_workloads.smallpage_usdc summary --cached
.venv/bin/python -m screening.binding_workloads.smallpage_usdc audit-wire
```

[实验实现](../../screening/binding_workloads/smallpage_usdc.py) · [同根点证明及物理页表示](../../screening/binding_workloads/page4k_index.py)
