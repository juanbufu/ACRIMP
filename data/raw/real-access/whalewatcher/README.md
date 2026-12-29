# ETH 地址批量余额查询的外部参照

固定主分支 77320b5861798fe9d39d019f2edc82e1e76d3064。499 份不同的 data/latest.json 发布版本，去除初始种子和一个 partial 后，497 份标记 ETH 来源为公共 JSON-RPC 且状态 ok 的自动刷新。应用每次发一个 HTTP 批，内含每个地址一次 eth_getBalance。按应用一个批次会观察到 3 次 11 地址、494 次 12 地址。6 月 26 日名单新增一个地址，监测持续至 11 月 5 日。没有记录服务端重试次数或精确查询高度；使用 latest。数据属于原生 ETH 余额查询，可以作为独立语义的负载对照。[源代码与固定提交](https://github.com/steliosk98/CryptoWhaleWatcher/blob/77320b5861798fe9d39d019f2edc82e1e76d3064/scripts/lib/sources.mjs) · [真实名单改动](https://github.com/steliosk98/CryptoWhaleWatcher/commit/833c76ed8935fe7b223288006d9fd467c16923b0)
