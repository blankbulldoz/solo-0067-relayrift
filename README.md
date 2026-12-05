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
4. 用「登记事实」导入符合下表格式的整卷，或向当前修订追加新的 `facts` 对象。例子位于 `examples/night-arc.json` 和 `examples/split-chime.json`。

## 跨案复核

值班交接需要判断本周第二次抖动与上周是否同一种时序。打开「跨案复核」面板，导入或载入一份复核文档，其中指定若干卷的**固定修订**、每卷候选事件所对应的**角色**，以及同一套角色间**时差条件**。各卷参考零点独立、互不对齐。

- 一份绑定为每个角色选择一个候选事件。只有**同一组绑定**在同一张差约束图上同时满足全部时差条件才算联合见证；逐条条件各自有解并不充分（典型情形是两段条件各能找到相差 4–6ms 的重试，却要求用同一次重试）。
- 每卷给出四档结论：**复发已证实**（完整枚举后唯一绑定，解释它为何对全部可行排布成立）、**可能复发**（存在联合见证但不唯一）、**排除**（枚举完所有绑定均形成矛盾环）、**材料不足**（候选事件缺失或修订自身冲突）。
- 每卷预留 10 秒预算。到点未查完时保留已证实的联合见证或已检查范围，并明确标注「还没查完」而非「已经排除」；续查游标可从同一深度优先位置继续，已重放的节点不重复计费。
- 浏览器中每条绑定候选都可点回该卷固定修订的封存快照证据。
- 演习材料 `examples/cross-cases/` 含三份同规模交接卷（每卷 8 角色、每角色 6 候选，至少两条时差条件跨钟域且共用一个角色）：`late-joint` 很晚才出现唯一联合见证、`partial-closed` 局部对得上却因闭环排除、`feasible-many` 绑定可行但没有固定绑定能覆盖全部排布；另有 `edge-cases` 覆盖两个重试、可变钟域和缺回执三个边界卷。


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
| `GET /api/folios/{id}/compare` | `old,new,left,right`；展示两个指定修订的裁决和事实变化。 |
| `GET /api/folios/{id}/handoffs`、`POST /api/folios/{id}/handoffs` | 列出交接件，或发送 `{revision,memo,pairs}` 封存。`pairs` 是两事件标识数组的数组。 |
| `GET /api/handoffs/{digest}`、`POST /api/verify` | 下载交接 JSON，或将该 JSON 原样提交到独立实例复算。 |
| `GET /api/cross-demos`、`POST /api/cross-demos/{id}` | 查询跨案演习，或发送 `{}` 载入固定交接卷与复核文档。 |
| `GET /api/cross-reviews`、`POST /api/cross-reviews` | 列出复核文档，或提交 `{format,id,title,roles,conditions,folios}` 保存。 |
| `GET /api/cross-reviews/{id}/run` | 读取复核文档及续查游标。 |
| `POST /api/cross-reviews/{id}/run` | `{time_budget,max_nodes,cursors,folio_key}` 运行联合绑定搜索，逐卷返回四档裁决与依据。 |
| `GET /api/cross-reviews/{id}/packet`、`POST /api/cross-verify` | 下载含游标的跨案交接卷，或在独立实例校验摘要与规范化契约。 |

`facts` 可包含 `clocks`、`events`、`calibrations`、`links` 四种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

跨案复核文档（`relayrift-cross-review/1`）中，`roles` 是角色标识数组（2–8 个），`conditions` 每条给出 `id,left,right,low,high`（右角色参考时间减左角色，闭区间毫秒），`folios` 每条给出 `folio,revision,label,candidates`，其中 `candidates` 以角色为键、值为该固定修订中的候选事件标识数组，每个角色至少一个、至多 24 个，同一卷内候选不得跨角色重复。时差条件可引用不同钟域的角色；卷之间不做参考时间对齐。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
