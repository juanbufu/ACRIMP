# Kim 式已验证祖先：Farcaster 整月配对实验

这里比较 **Kim 的祖先停止规则在本项目中的移植**，以及**同一移植再加入 ACRIMP 旁支选层**。两臂都不是 Kim 原版完整系统，第二臂也不是完整 ACRIMP。论文原文、复现时必须做的适配和我们添加的规则见[来源对照](baseline-provenance.zh-CN.md)。

固定工作量、缓存和计时边界见[事前协议](PROTOCOL.md)。原始输入与既有[数据说明](../cache-lifetime/data-window.md)一致。不因观察本次结果改变规则，也不把当月使用的客户端缓存假设解释为生产行为。

**结论：这套只留「每层一个已收见证」的祖先缓存没有从额外选层受益。** 在相同的 1 MiB 上限、每日清空设置下，两臂每条请求的长度完全相同；差异在回复。下表的「多传」以第一臂为分母，CPU 为同轮配对差的中位数（第二臂减第一臂）。

| 查询范围 | 笔数 | 只用已验证祖先 | 祖先 + 旁支选层 | 多传 | CPU 多用 |
|---|---:|---:|---:|---:|---:|
| 全月全部调用方 | 66,513 | 31,436,822 B | 31,523,829 B | 87,007 B（0.277%） | 0.178 s |
| 全部调用方换地址 | 35,654 | 24,826,100 B | 24,912,610 B | 86,510 B（0.348%） | 0.182 s |
| 签名核验服务全部 | 33,784 | 7,777,887 B | 7,792,421 B | 14,534 B（0.187%） | 0.015 s |
| 仅该服务换地址 | 3,590 | 1,513,500 B | 1,528,020 B | 14,520 B（0.959%） | 0.013 s |

同一父节点无论发它自己还是发一个后代，都先要传一个 32 B 摘要。发送后代还要指明深度；它进入不同层的单槽缓存，也会影响下次能否停在已验证祖先。全月确有 27,560 个旁支换发了后代，涉及 27,537 笔查询。可用旧祖先提前停止的查询，第一臂有 3,652 笔，第二臂为 2,901 笔。逐笔结账，第二臂只有 2 笔更短，总共省 64 B；27,538 笔更长，共多 87,071 B，其余 38,973 笔等长。两臂固定在这套收包、验证和单槽保留策略下，不能将差额解释为完整 ACRIMP 与 Kim 原系统的差额。

[原始分子、分母与配对 CPU](summary.csv) · [各轮 CPU 和字节](paired-runs.csv) · [逐笔盈亏汇总](wire-balance.csv) · [命中与替换次数](diagnostics.csv) · [固定实验版本](freeze.json)。三轮整月 CPU 差为 +0.166 至 +0.259 秒；换地址 CPU 只计这些查询本身，整月另计建树和更新等公共工作，两个数字不可相减解释为其余查询的 CPU。

在仓库根目录，确保现有 `work/cache-lifetime/inputs.tsv` 及其同名 JSON 已经按数据说明准备好，运行：

```sh
export PYTHONPATH=.
export PYTHONHASHSEED=0
.venv/bin/python results/kim-ancestor/freeze.py
.venv/bin/python results/kim-ancestor/replay.py --rep 0
.venv/bin/python results/kim-ancestor/replay.py --rep 1
.venv/bin/python results/kim-ancestor/replay.py --rep 2
.venv/bin/python results/kim-ancestor/summarize.py
.venv/bin/python results/kim-ancestor/diagnose.py
```

`freeze.py` 核对协议、编码器、驱动和输入是否与实测版本一致。`outputs/pair-*/` 存逐笔真实编码请求/回复长度、查询 CPU 和各自整轮汇总，各 arm 的三轮报文长度序列必须一致。`summarize.py` 还逐笔对齐先前整月的查询序号、区块、调用方、类型、日和冷缓存标签。`diagnose.py` 单独再跑两臂，核对报文长度序列与计时轮次一致后，统计有多少查询真正命中已验证祖先、多少次用后代替换旁支；这两次诊断的时间不计入表内 CPU。
