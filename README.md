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
5. 在「处置预演」载入预演示例：`rehearsal-duet` 演示两个冲突环共享一束（各有一束代价 3 的本地处置，共享束代价 5）外加一个不相交冲突；`rehearsal-duet-locked` 演示必保限制导致确定无解，值班台可看到仍挡住签收的证据；`rehearsal-merged` 是 24 组共享校时束的合并事故卷。开始预演得到预演单，可下载交同事复核，或缩小交接窗口观察未闭合的代价界。

## 处置预演

- 预演基于明确修订只读进行，不改动卷的当前修订。值班人在处置计划中给出可停用束（校时或链路条目成束、正整数代价、同一束只能整束停用）与必保条目；包含必保条目的束不能停用，已有搁置仍然有效。
- 预演在全部仍参与的证据恢复一致的前提下给出总代价最低的处置，平手时按束标识排序稳定选取，并对每一束给出起作用的冲突来源（只停用其余束时仍然成立的矛盾环）。
- 单次预演的交接窗口为 10 秒（`budget_ms`，上限 10000）。窗口结束还未证明最优时，预演单给出已经核实的可行处置及尚未闭合的代价界；连可行处置也未找到时明确标出（`no_feasible_within_window`），并与必保导致的确定无解（`infeasible`）区分。
- 预演单携带快照与摘要，另一位同事可提交复核入口以同一修订重算，确认处置确实一致、没有更便宜的组合；复核结论为 `confirmed`（可签收）、`open`（窗口内未闭合）或 `rejected`（预演单不成立）。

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
| `GET /api/rehearsal-demos`、`POST /api/rehearsal-demos/{id}` | 查询预演示例，或发送 `{}` 载入示例卷并取回处置计划。 |
| `POST /api/folios/{id}/rehearse` | `{revision,plan,budget_ms?}`，在指定修订上只读处置预演，返回预演单；`budget_ms` 省略时为 10000。 |
| `POST /api/rehearsals/verify` | 提交预演单复核，返回 `confirmed`、`open` 或 `rejected` 及重算结果。 |

`plan` 含 `bundles` 与可选 `keep`。束保存 `id,cost,items,note?`，条目为 `calibrations/…` 或 `links/…` 形式且同一条目只能入一个束；`keep` 列出必保条目，含必保条目的束整束不可停用。预演单 `outcome.status` 为 `optimal`（可签收）、`feasible_unproven`（可行处置未证最优，附代价下界）、`no_feasible_within_window`（窗口内未找到可行处置）或 `infeasible`（必保限制下确定无解，附挡住签收的证据）。

`facts` 可包含 `clocks`、`events`、`calibrations`、`links` 四种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
