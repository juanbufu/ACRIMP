# 紧凑前沿的公开核对向量

Ramabaja 与 Avdullahu 的 [Compact Merkle Multiproofs，§III-A、图 7](https://arxiv.org/pdf/2002.07648) 给出由已打开叶的位置推导验证顺序的办法。固定 16 个叶，从左起按 0 编号，打开 2、3、8、13。按“由底向上，同层从左到右”的规则，验证器要的旁支在 (层, 层内位置) 上依次为 (0,9)、(0,12)、(1,0)、(1,5)、(1,7)、(2,1)。

| 项 | 四条独立认证路径 | 同批紧凑证明 | 现有页内前沿 |
|---|---:|---:|---:|
| 查询叶秩 | 4 个 | 4 个 | 4 个 |
| 旁支摘要 | 16 个 | 6 个 | 6 个，同序 |
| 摘要载荷（32 B/个） | 512 B | 192 B | 192 B |
| 给每个旁支额外发送的位置 | 0 B（单条路径也可推出方向） | 0 B | 0 B |

本例省下 320 B，全部来自共享分支。在该等式中，查询叶秩、开叶值和公共认证头另计。原文给出算法，无统一的应用层整数宽度、非成员证明、快照或缓存报文标准。以下命令把各叶编码成一个确定性测试实例，用图中坐标直接取摘要作独立预期，然后用冻结项目的折叠器核对完整根。

```sh
.venv/bin/python - <<'PY'
from hashlib import sha256
from screening.daily_binding import auth
layers = auth._levels([sha256(bytes([i])).digest() for i in range(16)])
leaves = (2, 3, 8, 13)
coords = ((0,9), (0,12), (1,0), (1,5), (1,7), (2,1))
expected = b''.join(layers[d][i] for d,i in coords)
actual = auth._frontier(layers, leaves, 16)
assert expected == actual and len(actual) == 192
assert sum(len(auth._frontier(layers, [i], 16)) for i in leaves) == 512
reader = auth._Reader(actual)
assert auth._recover({i: layers[0][i] for i in leaves}, 16, reader) == layers[-1][0]
reader.done()
PY
```
