# Disperse–USDC 原图布局复验

Ethereum 主网 2025 年第四季度 Disperse–USDC 付款执行轨迹。250 至 330 项黑名单，用原图的 256 个逻辑分片、相同位置与根的 HMAC 验证，每会话最多 1 MiB 持久缓存。每条已执行收款腿对应一次冻结状态验证。caller 口径由一个合约共享缓存。payer 口径按 137 个实际付款交易发送者各自冷启。两种缓存部署使用同一批 20,354 次查询和 126 组管理写入。链下查询与缓存为实验部署。

从项目根目录执行以下命令。前两份旧结果目录（results/independent-confirmation 及 results/hybrid-policy）提供逐查询双向应用字节作为核对依据。

```sh
for rep in 0 1 2; do
  (
    for split in caller payer; do
      .venv/bin/python -m screening.binding_workloads.hybrid_usdc_comparison "$split" --rep "$rep" || exit 1
    done
  ) &
done
wait
.venv/bin/python -m screening.binding_workloads.hybrid_usdc_comparison summarize
```

每种会话部署、每次重复均在同一进程内运行全部 11 个方法；各查询按查询位置和重复号轮换运行顺序。三个重复可同时执行。本次环境为 Apple M5、macOS 27.0.1、CPython 3.14.3。运行器逐条核对每个方法的请求、响应长度，核对查询量、会话量、写入量、输入摘要、初末根、逐读根和返回值的联合摘要，并检查每个会话持久缓存峰值。候选策略沿用上次冻结规则。

usdc-{caller,payer}-{0,1,2}-queries.csv.gz 为每次真实查询的逐方法账本，同名前缀 CSV 为每轮汇总。usdc-summary.csv 含三轮总 CPU 中位数、各方法双向应用字节，以及组合版 rent 相对于同一行对手的节流比例与逐轮配对 CPU 差值中位数及范围。正的 rent_minus_arm_ms 表示组合多耗 CPU。CPU 是两端本机进程时间，包含完整查询调用、会话配置、建索引与写维护。PICKLE 的服务端登记及逐写更新、整表日志维护、组合的元数据和路由均纳入各自计时。输入读取、旧结果逐条核对、输出写盘等实验框架开销在计时区间外。每次重复都使用同一输入；三次 CPU 的范围用于描述本机波动。网络传输时延另行度量。
