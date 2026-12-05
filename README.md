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
4. 用「登记事实」导入符合下表格式的整卷，或向当前修订追加新的 `facts` 对象。例子位于 `examples/night-arc.json`、`examples/split-chime.json` 和 `examples/joint-window.json`。
5. 打开第三个演习样本「联合窗口计数验收」，在「联合窗口计数」勾选事件集合（或用快捷组），设定半开窗口与搜索上限后计算：页面同时给出同一可能时序内可同时入窗的最少、最多条数，以及各自一份通过全部在用证据复算的时间排布；搜索触顶时会明确列出尚未证明的极值。

## 同源 JSON 接口

| 方法与路径 | 主要参数与结果 |
| --- | --- |
| `GET /api/ready` | 存储可读时返回 `ready`。 |
| `GET /api/demos`、`POST /api/demos/{id}` | 查询样本，或发送 `{}` 载入样本。 |
| `GET /api/folios`、`POST /api/folios` | 列出卷，或提交 `{id,title,facts}` 创建修订 1。 |
| `GET /api/folios/{id}` | 可选 `revision`，读取指定快照。省略时取当前修订。 |
| `POST /api/folios/{id}/append` | `{expected,facts}`，追加证据。完全一致的重送可以在新修订上确认。 |
| `POST /api/folios/{id}/hold` | `{expected,kind,id,hold}`；`kind` 为 `calibrations` 或 `links`。 |
| `GET /api/folios/{id}/timeline` | 可选 `revision`。返回全部事件范围或矛盾环。 |
| `GET /api/folios/{id}/pair` | `left,right`，可选 `revision`。范围定义为右事件时间减左事件时间。 |
| `GET /api/folios/{id}/window` | `start,end`，可选 `revision`。窗口含起点、不含终点。 |
| `GET /api/folios/{id}/joint-window` | 联合窗口计数：`start,end`，`events`（可重复或逗号分隔），可选 `revision,limit`。返回同一次可能时序内所选事件的最少/最多入窗条数、证明状态与两份完整可行排布；`window-count`、`joint-count`、`joint` 为同义路径，带 `events` 的 `/window` 也按联合计数处理。 |
| `POST /api/folios/{id}/joint-window` | 同 GET，请求体 `{revision,start,end,events:[...],limit?}`，适合事件集合较大时读取 JSON。 |
| `GET /api/folios/{id}/compare` | `old,new,left,right`；展示两个指定修订的裁决和事实变化。 |
| `GET /api/folios/{id}/handoffs`、`POST /api/folios/{id}/handoffs` | 列出交接件，或发送 `{revision,memo,pairs}` 封存。`pairs` 是两事件标识数组的数组。 |
| `GET /api/handoffs/{digest}`、`POST /api/verify` | 下载交接 JSON，或将该 JSON 原样提交到独立实例复算。 |

`facts` 可包含 `clocks`、`events`、`calibrations`、`links` 四种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

## 联合窗口计数

单事件窗口裁决只回答「这一条是否可能在窗」；联合计数回答值班影响统计真正需要的问题：在**同一次**满足整卷全部在用证据的时间排布里，所选事件最多/最少有多少条同时落在半开窗口 `[start,end)`。

- 计算以修订快照中所有参与约束（事件误差边、校时、链路，且排除已搁置证据）为准；只选部分事件时，其余事件与证据仍参与求解。矛盾卷返回与 `/timeline` 相同的负权环，不出具计数。
- 每个极值返回 `count`、`proven`、`basis` 和一份 `arrangement`：含全部钟域偏移与全部事件参考时间、所选事件的逐行判定，以及对全部在用差分边的逐条复算结果 `evidence_check`。
- 搜索是带预算的三元判定（每事件：窗内 / 起点前 / 终点后），`limit` 为约束检查次数上限（默认 4096，可用环境变量 `RELAYRIFT_JOINT_LIMIT` 改默认值，网页表单与请求参数可逐次覆盖）。搜索穷尽或极值已达全局界（最少不低于必在内条数、最多不高于必在内加未定条数）时标记 `proven:true`；触顶时 `unproven` 列出 `minimum`/`maximum` 中尚未证明的极值，`notice` 用中文说明，并仍返回已找到且通过校验的排布。
- 演习样本 `joint-window`（联合窗口计数验收）固化了题目级验收输入：未接参考钟的 `silent` 域中 `iso-zero`（本地 0、零误差）与 `iso-eight`（本地 8、零误差）在 `[100,108)` 下单看均可入窗、任何排布至多一条（最多排布为 100 与恰好终点 108）；跨钟域链路 `cross-gap-eight`（`cross-a → cross-b` 固定差 8ms）使 `cross-a/cross-b` 这组单看都有机会的候选不能同时入窗；`start-tick=100` 计入、`end-tick=108` 落在被排除的窗口终点。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料，共 13 项流程，其中 `python3 -m relayrift.inspection joint` 专门复算联合窗口计数的 0/1 极值、终点边界、搜索上限声明、POST/GET 一致性与矛盾卷。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
