# 自适应查询实验使用的 Ethereum 事件窗口

先定日期，再读取名单和查询结果。开发集沿用 2022 年 4 月 1 日，留出 4 月 8 日和 4 月 15 日，均为星期五的完整 UTC 日。三天区块互不相交。按相同星期选日可减少周内差异，因此实验只覆盖当月的三个星期五。

| 用途 | UTC 日期 | 三币事件首末区块（含两端） | USDC | USDT | DAI | 转账数 | 独立收款地址 |
|---|---|---:|---:|---:|---:|---:|---:|
| 开发 | 04-01 | 14,497,034–14,503,464 | 64,383 | 97,038 | 10,014 | 171,435 | 74,275 |
| 留出 | 04-08 | 14,541,847–14,548,184 | 53,093 | 86,638 | 7,546 | 147,277 | 64,692 |
| 留出 | 04-15 | 14,586,628–14,593,048 | 47,650 | 80,587 | 6,455 | 134,692 | 58,835 |

两份留出日文件分别扫描 2,002,890、2,008,375 条 Ethereum 主网事件日志。每个日分区只有一个 Parquet 对象，读取所有行组。按 USDC、USDT 和 DAI 三个固定主网合约地址、Transfer 签名、3 个 ABI topics 和 32 字节金额取数。转账金额保留精确十进制字符串。每一行检查 UTC 日期，按交易哈希与 log index 检查事件唯一性。下载来自 [4 月 8 日 AWS 公共对象](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2022-04-08/part-00000-e4cf700d-9ec7-411c-821f-a852d97074f1-c000.snappy.parquet)、[4 月 15 日 AWS 公共对象](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2022-04-15/part-00000-ca14edbc-c4ac-43ae-bbfd-90d082384622-c000.snappy.parquet)。

另用 DuckDB 独立读取两个源 Parquet 与两个派生 JSONL，对区块、UTC 时间戳、区块哈希、交易哈希、日志位置、合约、付款方、收款方和精确金额作双向多重集差集。两日结果均为源端缺失 0、派生端多出 0。

读取接口按区块号和 log index 排序。缩短窗口时，使用完整区块或 UTC 时间边界。名单版本与查询到达频率由上层回放提供。完整性核对以 AWS 源分区为基准，区块链共识对源分区的独立验证在本实验范围之外。

```python
from queryscreen.adaptive_data import TRAIN_DAY, TEST_DAYS, load_day
rows = load_day(TEST_DAYS[0])
```

复跑时直接读取本地派生文件，只需 Python 标准库。重新获取数据时从仓库根目录执行下列步骤，使用 DuckDB 读取 Parquet。输入对象长度、源与派生文件摘要及计数分别保存在 04-08 清单 `data/raw/adaptive-windows/2022-04-08.json` 和 04-15 清单 `data/raw/adaptive-windows/2022-04-15.json`。

```sh
mkdir -p work/adaptive-windows
for day in 2022-04-08 2022-04-15; do
  curl -fLsS "https://aws-public-blockchain.s3.us-east-2.amazonaws.com/?list-type=2&prefix=v1.0/eth/logs/date%3D$day/" -o "work/adaptive-windows/$day.xml"
  object_key=$(sed -n 's/.*<Key>\([^<]*\)<\/Key>.*/\1/p' "work/adaptive-windows/$day.xml")
  curl -fLsS "https://aws-public-blockchain.s3.us-east-2.amazonaws.com/$object_key" -o "work/adaptive-windows/$day.parquet"
done
uv run --no-project --with duckdb==2.0.0 --python 3.13 python -m queryscreen.adaptive_data 2022-04-08 2022-04-15
```

## 后续独立确认集

为名单和索引同时变化的回放，另取 4 月 22 日、4 月 29 日两个完整 UTC 日。两天是初筛窗口之后连续两个星期五，数据准备只处理源日志。五天区块窗口均互不重叠。确认日期在加载器中作为 `CONFIRM_DAYS` 单独提供。

| UTC 日期 | 三币事件首末区块（含两端） | 全部源日志数 | USDC | USDT | DAI | 三币转账数 | 独立收款地址 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 04-22 | 14,631,357–14,637,770 | 2,052,650 | 51,139 | 80,028 | 7,182 | 138,349 | 58,708 |
| 04-29 | 14,675,906–14,682,281 | 2,100,560 | 63,707 | 97,096 | 7,566 | 168,369 | 71,499 |

使用相同的唯一完整分区、三合约和字段规则。独立 SQL 对源分区与派生文件逐字段进行双向多重集对照，两天的两侧差集均为 0，加载器也已实读。将上方复现命令中的两个日期替换为 `2022-04-22 2022-04-29` 即可重新生成。04-22 输入清单 `data/raw/adaptive-windows/2022-04-22.json` · 04-29 输入清单 `data/raw/adaptive-windows/2022-04-29.json` · [04-22 AWS Parquet](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2022-04-22/part-00000-158049b5-b177-4b14-880b-483ba4d74052-c000.snappy.parquet) · [04-29 AWS Parquet](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2022-04-29/part-00000-7f8d22c6-d861-4f63-858e-1a73ef87e8d5-c000.snappy.parquet)。

## 更新频率切换的单日检验

2022 年 5 月 6 日 UTC 的完整分区单独标记为 `SHIFT_DAY`，承接 4 月 29 日之后的第一个星期五。源日志 2,050,620 条，三币转账 158,995 条（USDC 61,536、USDT 88,768、DAI 8,691），覆盖 66,958 个独立收款地址。三币事件首末区块为 14,720,259–14,726,563，均位于此前所有日期之后。沿用相同的原始文件检查和 SQL 全字段双向多重集核对，两侧差集均为 0，已通过加载器实读。05-06 输入清单 `data/raw/adaptive-windows/2022-05-06.json` · [05-06 AWS Parquet](https://aws-public-blockchain.s3.us-east-2.amazonaws.com/v1.0/eth/logs/date=2022-05-06/part-00000-ccb515c4-2a07-46ba-9485-ded0f6d111f9-c000.snappy.parquet)。
