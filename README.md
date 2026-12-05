# 时岔 Relayrift

时岔供 SRE 值班员复核跨主机事故。将本地时间、时钟校准范围和链路记录放进同一份复盘卷，检查哪些事件必然在先、哪些影响毫秒仍不确定、哪些证据无法同时成立。时序的原始依据随交接件一并带走，接班实例可独立复算。

## 本地运行

需要 Python 3.10 或以上和现代浏览器。服务使用 Python 标准库与 SQLite，前端使用 HTML、CSS、原生 JavaScript。启动与演习均可离线运行。

```sh
python3 -m relayrift
```

在浏览器打开 `http://127.0.0.1:8976`。默认数据库为 `.relayrift/relayrift.sqlite3`，可用 `--data /path/to/file` 指定独立卷库，用 `--port 8977` 并行启动接班实例。监听地址固定为 `127.0.0.1`。进程退出再启动后，卷、修订和已封存的交接件可从原库读取。

## 演习操作

1. 点「载入演习样本」，打开「北廊写入抖动」。参考时序给出事件可落入的时间范围。隔离观测器的事件没有绝对时间，选择「观测器探针发出／结束」仍可核对出有限时差。
2. 切换「回流链路争议」，阅读由原始证据形成的冲突环。搁置 `relay-claim` 后，当前修订恢复可复核；切回修订 1 可查看原始矛盾。用「修订对照」检查前后裁决及搁置项。
3. 在「事件对照」选中需交接的两条事件，在「封存与交接验收」写入说明并封存。下载 JSON，可放入另一个独立实例的「离线交接件」复算。
4. 用「登记事实」导入符合下表格式的整卷，或向当前修订追加新的 `facts` 对象。例子位于 `examples/night-arc.json`、`examples/split-chime.json`、`examples/back-jump.json`、`examples/segment-arrival.json`（追加材料 `examples/segment-arrival-append.json`）与 `examples/segment-ambiguous.json`。
5. r005 起支持主机事故中重新校时导致的本地毫秒向后跳变：打开「回跳双 840」可看到同一钟域两条事件都报本地 `840 ms`、采集序号分居跳变起始序号 `J=20` 两侧，跨段链路 `cross-840-order` 把真实先后约束为 `tap-old 在先，[6000,9000] ms`；搁置该链路后只剩宽松段校时，裁决回到未定。「采集段与归段判定」面板给出每个事件的归段、判定依据和现场提示。

### 采集段（同钟域内的校时回跳）

旧模型一个钟域只有一个偏移、贯穿整卷。新材料在不改变旧口径的前提下增加三类可选字段，旧卷与旧交接件无需迁移：

- 事件可选 `seq`：同一钟域内的采集序号（整数，从 0 起）。
- 新增 `facts.jumps` 数组，每条 `{id, clock, seq, source}` 给出明确的跳变起始序号 `J`。约定 **`seq == J` 的观测归新段 `post`**，`seq < J` 归跳变前段 `pre`。归段只按序号与 `J` 比较，与材料/事件送达顺序无关，因此迟到事件乱序送达也能正确归段。
- 校时条目可选 `left_segment` / `right_segment`，取值 `pre` 或 `post`，标明该证据约束的是哪个采集段的偏移；跨同一钟域两段的校时两端都要带段标记（如 `left:"gantry", right:"gantry", left_segment:"pre", right_segment:"post"`）。`ref` 端不能标段；给没有跳变证据的钟域标段会被原子拒绝（HTTP 400）。

`GET /api/folios/{id}/segments` 返回钟域分段、逐事件归段（含规则与序号区间）和 `notices` 提示。事件缺 `seq`、跳变序号互相矛盾、或跳变钟域上的校时未标段时，材料仍可登记，分析给出带 `hint` 的可操作提示（回主机日志补序号并以新事件编号补交、搁置未标段校时后以新证据编号补交带段标记校时、核对冲突回执后导入边界正确的新卷）；依赖未判定段节点的同值对照会降级为 `ambiguous`（归段未定），不输出虚假先后。

兼容性物证：`fixtures/legacy/handoff-night-arc-r1-baseline.json` 是由初始基线代码（提交 `18b2ca4`）封存的 `relayrift-handoff/1` 交接件（night-arc 修订 1，`queue→degrade = before [9,15]`，摘要 `2afcdd02…`）。扩展后的代码导入旧卷所得规范化快照与该件快照逐键一致，`POST /api/verify` 在本实例和独立实例都原样复算通过。端到端走查可运行 `python3 tools/segment_walkthrough.py`（先按脚本头注释启动 8976/8977 两个实例），结果写入 `reports/r005-segment-walkthrough.md` 与 `reports/r005-transcript.json`。

## 同源 JSON 接口

| 方法与路径 | 主要参数与结果 |
| --- | --- |
| `GET /api/ready` | 存储可读时返回 `ready`。 |
| `GET /api/demos`、`POST /api/demos/{id}` | 查询样本，或发送 `{}` 载入样本。 |
| `GET /api/folios`、`POST /api/folios` | 列出卷，或提交 `{id,title,facts}` 创建修订 1。 |
| `GET /api/folios/{id}` | 可选 `revision`，读取指定快照。省略时取当前修订。 |
| `POST /api/folios/{id}/append` | `{expected,facts}`，追加证据。完全一致的重送可以在新修订上确认。 |
| `POST /api/folios/{id}/hold` | `{expected,kind,id,hold}`；`kind` 为 `calibrations` 或 `links`。 |
| `GET /api/folios/{id}/timeline` | 可选 `revision`。返回全部事件范围或矛盾环；分段卷附带 `segments` 与 `notices`。 |
| `GET /api/folios/{id}/segments` | 可选 `revision`。返回钟域分段、逐事件归段规则与可操作提示。 |
| `GET /api/folios/{id}/pair` | `left,right`，可选 `revision`。范围定义为右事件时间减左事件时间；分段卷附带两端归段、节点中文标签与归段状态。 |
| `GET /api/folios/{id}/window` | `start,end`，可选 `revision`。窗口含起点、不含终点。 |
| `GET /api/folios/{id}/compare` | `old,new,left,right`；展示两个指定修订的裁决和事实变化。 |
| `GET /api/folios/{id}/handoffs`、`POST /api/folios/{id}/handoffs` | 列出交接件，或发送 `{revision,memo,pairs}` 封存。`pairs` 是两事件标识数组的数组。 |
| `GET /api/handoffs/{digest}`、`POST /api/verify` | 下载交接 JSON，或将该 JSON 原样提交到独立实例复算。 |

`facts` 可包含 `clocks`、`events`、`calibrations`、`links`、`jumps` 五种数组（旧卷只有前四种，照常读取）。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source` 并可选 `seq`（同钟域采集序号），跳变边界保存 `id,clock,seq,source`，区间证据保存 `id,left,right,low,high,source`；校时证据可选 `left_segment`、`right_segment`（`pre`/`post`）标明约束的采集段。校时条目给出右钟域（或右采集段）偏移减左钟域（或左采集段）偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围，事件 ID 不变，因此跨段链路天然可用。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。r005 新增：

- `python3 -m relayrift.inspection segments`：双 840 归段、跨段链路搁置/恢复、追加乱序归段、歧义提示与段合约拒绝；
- `python3 -m relayrift.inspection legacy`：用 `fixtures/legacy/` 中的基线旧交接件核对导入快照一致性、历史时序与本实例/独立实例复验。

端到端值班台走查（需要先启动 `python3 -m relayrift --port 8976` 与 `--port 8977` 两个实例）：

```sh
python3 tools/segment_walkthrough.py
```

脚本通过与浏览器相同的 `/api` 入口完成全部导入、追加、搁置、对照、封存与独立复验，并写出 `reports/r005-segment-walkthrough.md`。
