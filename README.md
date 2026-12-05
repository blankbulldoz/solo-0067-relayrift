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
3. 在「事件对照」选中需交接的两条事件，在「封存与交接验收」写入说明并封存。不选祖件时按原版导出整包 JSON；选择已封存的祖件时，只带走新增事实、参与状态变化和重新裁定的结论，生成较小的补交件。
4. 把整包或补交件交给另一个独立实例：勾选「仅复算」或「复算并入库」。接收端完全离线，凭已验证的祖件还原并重算；值班台列出本次结论依赖的整段补交链。缺少中间补件、拿错同号祖件或补交件改写祖件同标识记录时，各自返回可分辨的拒收理由（见下表），已通过的结论不受影响。
5. 用「登记事实」导入符合下表格式的整卷，或向当前修订追加新的 `facts` 对象。例子位于 `examples/night-arc.json` 和 `examples/split-chime.json`。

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
| `GET /api/folios/{id}/handoffs`、`POST /api/folios/{id}/handoffs` | 列出交接件，或发送 `{revision,memo,pairs}` 按历史修订封存整包。`pairs` 是两事件标识数组的数组。 |
| `POST /api/folios/{id}/supplements` | `{parent,revision,memo,pairs}`；`parent` 是已封存祖件的摘要，封存同卷较晚修订的补交件。 |
| `GET /api/handoffs/{digest}`、`GET /api/handoffs/{digest}/lineage` | 下载交接 JSON，或只读回读本机持有的祖件链（含缺口位置）。 |
| `POST /api/verify` | 将整包或补交件原样提交到独立实例复算，返回结论与完整补交链。 |
| `POST /api/archive/handoffs` | `{packet}`；先复算再写入接收端交接库，不写事故事实。 |

补交件带完整修订快照、内容摘要、祖件内容身份、新增事实、参与状态变化及逐对结论前后状态。接收端只接受内容身份与所声明祖件一致的链；拒收以 HTTP 422 返回 `reason`：

| `reason` | 含义 |
| --- | --- |
| `missing_ancestor` | 缺少声明的祖件，需补齐中间补交件。 |
| `ancestor_identity` | 同卷同修订号已有不同内容，所声明祖件无法按身份还原。 |
| `identity_conflict` | 补交件试图改写祖件中同标识记录，错误信息列出具体条目。 |
| `revision_occupied` | 接收端已有同卷同修订号但内容不同的交接件。 |
| `replay_mismatch`、`digest_mismatch`、`snapshot_invalid`、`unsupported_format`、`archive_corrupt` | 摘要、快照或复算不一致。 |

`facts` 可包含 `clocks`、`events`、`calibrations`、`links` 四种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。`supplement` 一项链式封存三次补交，并逐一复现缺少中间补件、拿错同号祖件、改写祖件同标识记录和同号异内容占用等拒收。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
