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
| `POST /api/switch/seal` | 旧入口关闭边界。可发 `{era,revision,memo,pairs}` 现场封存，或发 `{era,digest}` 采用已登记的封存材料。返回交接记录与边界摘要。此后旧入口所有写入返回 423。 |
| `POST /api/switch/evaluate` | 新入口只读预演：提交交接记录，返回 `confirm`/`replay`/`conflict`/`stale` 及可查卷号、修订链摘要、封存摘要。不写入。 |
| `POST /api/switch/adopt` | 新入口接管：校验交接记录与封存材料，按判定补齐修订链并建立 `active` 边界。落后于本地水位的记录返回 410。 |
| `GET /api/switch/boundary`、`GET /api/switch/transfer`、`GET /api/switch/log` | 读取边界摘要、交接记录与交接日志。 |

`facts` 可包含 `clocks`、`events`、`calibrations`、`links` 四种数组。钟域保存 `id,label`，事件保存 `id,clock,label,local,error,source`，区间证据保存 `id,left,right,low,high,source`。校时条目给出右钟域偏移减左钟域偏移的范围，允许引用 `ref`。链路条目给出右事件参考时间减左事件参考时间的范围。缺失边界以 JSON `null` 表示。更新入口比较 `expected`，过期返回 HTTP 409，数据校验失败返回 400，指定快照或产物不存在返回 404。已建立 `active` 边界的新入口上，迟到的旧 `expected` 会重放到当前修订；同一证据标识若已是不同内容，返回 400 并附 `conflict.detail`。

## 双实例交接演习

`python3 -m relayrift.rehearsal.driver --root /tmp/relayrift-drill` 在本机启动两个真实进程（默认端口 8976/8977，占用时自动改用空闲端口），分别使用 `outgoing.sqlite3` 与 `incoming.sqlite3` 两个独立持久目录。一次运行会注入并记录下列故障，再自动复验：

| 故障 | 注入位置 | 可独立复验的结果 |
| --- | --- | --- |
| `wal-tear` | 写入事务提交前先 checkpoint 并复制主库，提交后记录 WAL 摘要；日志 `stage` 为 `before-write`/`after-commit` | 只打开主库副本看到旧水位，WAL 感知打开看到已提交修订 |
| `lose-request` | 读完请求体、执行写入之前（`stage: before-write`） | 客户端断开且水位不变 |
| `lose-response` | 写入提交之后、写回响应之前（`stage: after-commit`） | 客户端断开但水位前进了 |

产物都在 `--root` 下：`transfer.json` 是交接记录（卷号、修订链、事实与封存摘要），`report.json` 逐条记录每个演练步骤，`fault.log` 是 JSON-lines 故障位置，`main-only/` 是主库单独副本，`commands.txt` 是可复制执行的本机启动、封存、验收、切换与复验命令。复验可重复执行：

```sh
python3 -m relayrift.rehearsal.checks --root /tmp/relayrift-drill
python3 -m relayrift.rehearsal.driver --root /tmp/relayrift-drill
```

`checks` 在每个判定处用产物重新推导结论：承包故障位置与阶段、核对主库副本落后于 WAL 感知读取、复算交接记录摘要、比对新旧修订链、确认迟到写入被重放、同号异内容以 400 停止、旧入口返回 423、落后记录返回 410。

## 运行检查

```sh
python3 -m compileall -q relayrift
python3 -m relayrift.inspection all
```

检查使用临时数据库、真实 HTTP 服务和随仓库提供的合成材料。可用 `python3 -m relayrift.inspection --help` 选择某项流程。自动化测试延后。
