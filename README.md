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

## 采证计划

交接窗口内往往只来得及发少数校时探针。工作台的「采证计划」在固定修订上枚举预算内的探针组合，先比**最坏能保证解决的争议条数**，再比花费；同分时按探针标识稳定排序。一条争议只有在对每个仍与原证据相容的回包世界都给出严格先后时才算解决；只可能落在同刻的回包组按允许的未解情形处理，两个方向都仍可能的回包组则不计入保证。

- 每支探针只测一个钟域偏移差 `O[right] − O[left]`，花费为非负整数，回包档位是 4–6 个互不重叠的整数区间：首档下界无界、末档上界无界，相邻档位必须连续，交界整数只归下侧一档。
- 页面与 `GET /api/folios/{id}/plan` 给出推荐组合、花费、最坏保证、仍未解争议，以及每个已解争议的所选回包和最紧路径；`limit=N` 可先出预览，返回 `complete=false` 与仍可能改变推荐的争议清单，未算完时面板保留已核实的回包依据。
- `GET /api/drill` 返回内置验收演习：三个整体未锚定的钟域 A、B、C，预算 1 与 2 各自的最坏保证，以及两支探针各报 +1 的组合能否发生。
- `GET /api/swarm` 返回 18 支探针的交接演习（9 支互有关联、9 支独立链路，预算 5）：推荐组合、仍在比较的候选、最坏仍未解的争议。

| 方法与路径 | 主要参数与结果 |
| --- | --- |
| `GET /api/folios/{id}/plan` | `budget`、`revision`，可重复 `dispute=左~右`。返回推荐与候选组合、最坏保证、未解争议、复核路径。 |
| `GET /api/drill`、`GET /api/swarm` | 内置验收演习与 18 探针交接演习的复算结果。 |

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

`facts` 可包含 `clocks`、`events`、`calibrations`、`links`、`probes` 五种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`，候选探针保存 `id,left,right,cost,tiers,source`，每个档位为 `{code,low,high}`，`low`/`high` 缺失表示无界。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
