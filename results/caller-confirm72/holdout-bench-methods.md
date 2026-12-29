# 三臂回放与数据列

在仓库根目录复现三轮进程隔离计时和一次单独的复用追踪：

```sh
.venv/bin/python -m screening.binding_workloads.caller_confirmation data/raw/farcaster-next72h/inputs.tsv discovery-bench
.venv/bin/python -m screening.binding_workloads.caller_confirmation data/raw/farcaster-caller-confirm72h/inputs.tsv holdout-bench
```

进程对每个调用方从空缓存开始，执行完整 I/Q/W 输入。三臂沿用相同的点证明、4 KiB 页、1 MiB 持久缓存上限、短地址引用、验根与逐键真值检查。每个读的真实位置及根的汇总摘要在九次运行间一致。每个输入的序列化摘要与对应 inputs.json 相符。重复仅度量本机 CPU 变化。流量是单播远端查询请求与回复的应用字节。PICKLE 的发布者仍执行全部订阅、写入和撤销，发布者内部共享材料的签发与修补量另列在 runs.json。

每个窗口同名文件前缀为 discovery-bench 或 holdout-bench：

- `-runs.json` 保存三臂×三轮的原始计时、输入与根摘要。轮次依次轮换首个方法。
- `-summary.csv` 给出目标、其他调用方和全窗的独立流量及 CPU。目标/其他 CPU 仅含各自会话初始化和已验证查询（含 PICKLE 查询时订阅）；全窗另计一次认证索引建树、全部状态写、PICKLE 发布者创建与写维护。源数据采集解码、输入加载、独立账本探针、网络等待均不计入。CPU 对比给出三轮同轮差值的中位数，它可能不同于单独取 CPU 中位数再相减。
- `-totals.csv`、`-days.csv` 保留各轮的分组测量。第 1–3 日为从窗口起点开始的连续 24 小时，每天 43,200 个 OP 区块。
- `-target-queries.csv` 保存目标每次查询在三种方法中的字节数。seq 是全窗从一开始的查询序号，target_seq 是单调用方序号。三个合计均独立对账至全量计时报表。
- `-target-assets.csv` 沿用发现窗的 History 定义。first_direct 为同一调用方在节点变动前第一次把该节点作为直接证明边界使用的全窗序号；0 表示未观测到。target_gap 为两次访问在该调用方序列中的序号差。group_shadow_B 为抹去该读上所有首次复用节点后的增加量，同一读会在多条节点记录中重复，只能按读计一次。机制追踪含全部真实写及 PICKLE 的全部读者活动，未把计时结果与影子编码混用。
