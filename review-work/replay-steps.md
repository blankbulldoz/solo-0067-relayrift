# 可重放步骤手册（临时数据库，可离线复算）

所有命令在仓库根目录执行；数据库放在临时目录，进程结束后可直接删除，不触碰默认卷库 `.relayrift/`。

## 0. 一键脚本重放（推荐）

```sh
python3 -m compileall -q relayrift          # 语法检查
python3 -m relayrift.inspection all         # 基线 12 项自检（自带临时库）
python3 -I review-work/replay_notice.py     # 本通告全流程重放，18 项断言
```

产物：`review-work/review-record.json`（含每一步原始响应、证据路径、两份交接件摘要）。
脚本用 `python3 -I` 隔离运行，并在内部显式插入受信仓库路径，不会从 CWD 或脚本目录加载旁路模块。

## 1. 起一个只使用临时库的本地实例

```sh
DB="$(mktemp -d)/relayrift.sqlite3"
python3 -m relayrift --data "$DB" --port 8977
# 另一终端：
B=http://127.0.0.1:8977/api
```

## 2. 载入内置 split-chime，固定原修订（修订 1）

```sh
curl -s -X POST "$B/demos/split-chime" -H 'Content-Type: application/json' -d '{}'
curl -s "$B/folios/split-chime/timeline?revision=1"
# 预期：status=conflict，total=-6，cycle 含 links/relay-claim、event/send、
#       calibrations/far-anchor、event/receive 四条边
```

## 3. 验证矛盾修订不可封存

```sh
curl -s -X POST "$B/folios/split-chime/handoffs" -H 'Content-Type: application/json' \
  -d '{"revision":1,"memo":"原修订矛盾，不得封存","pairs":[["send","receive"]]}'
# 预期 HTTP 400：{"error":"证据冲突的修订无法封存"}
```

## 4. 现场方更正：搁置转发方链路见证（修订 1 → 2）

```sh
curl -s -X POST "$B/folios/split-chime/hold" -H 'Content-Type: application/json' \
  -d '{"expected":1,"kind":"links","id":"relay-claim","hold":true}'
curl -s "$B/folios/split-chime/pair?left=send&right=receive&revision=2"
# 预期：{"min":2,"max":6,"status":"before", ...}
# upper_proof 权重和 = 6；lower_proof 权重和 = -2（对应下界 2）
```

## 5. 写入保护与搁置可逆性

```sh
# 过期 expected：
curl -s -X POST "$B/folios/split-chime/hold" -H 'Content-Type: application/json' \
  -d '{"expected":1,"kind":"links","id":"relay-claim","hold":true}'
# 预期 HTTP 409：当前修订为 2

# 恢复搁置（修订 2 → 3），矛盾必须原样回来：
curl -s -X POST "$B/folios/split-chime/hold" -H 'Content-Type: application/json' \
  -d '{"expected":2,"kind":"links","id":"relay-claim","hold":false}'
curl -s "$B/folios/split-chime/timeline?revision=3"     # 预期 status=conflict, total=-6

# 再搁置（修订 3 → 4），回到可封存的现场方口径：
curl -s -X POST "$B/folios/split-chime/hold" -H 'Content-Type: application/json' \
  -d '{"expected":3,"kind":"links","id":"relay-claim","hold":true}'
curl -s "$B/folios/split-chime/compare?old=1&new=4&left=send&right=receive"
# 预期 before.status=conflict，after.status=before，held=["links/relay-claim"]，
# added/absent 均为 []（原始事实零改动）
```

## 6. 封存现场方交接件

```sh
curl -s -X POST "$B/folios/split-chime/handoffs" -H 'Content-Type: application/json' \
  -d '{"revision":4,"memo":"现场方：仅签署本站校时范围，relay-claim 已搁置，时差界 [2,6] ms","pairs":[["send","receive"]]}' \
  | tee /tmp/site-packet.json
# 预期 digest = 923ead79d8cb7e0e7c64e64094b96d258e489d2438949eed71a19f3f91cbdfa7
```

## 7. 编审专用转发方版本（独立 folio，明示前提）

```sh
curl -s -X POST "$B/folios" -H 'Content-Type: application/json' -d '{
  "id":"split-chime-relay","title":"转发方单证据版本（编审专用）","facts":{
    "clocks":[{"id":"near","label":"探测侧采集器"},{"id":"far","label":"汇集侧采集器"}],
    "events":[
      {"id":"send","clock":"near","label":"探测侧发送","local":140,"error":0,"source":"探测日志 / seq 4"},
      {"id":"receive","clock":"far","label":"汇集侧接收","local":131,"error":0,"source":"汇集记录 / seq 60"}],
    "calibrations":[
      {"id":"near-anchor","left":"ref","right":"near","low":0,"high":0,"source":"探测侧参考时钟比对"},
      {"id":"far-anchor","left":"near","right":"far","low":11,"high":15,"source":"短周期校准回执"}],
    "links":[{"id":"relay-claim","left":"send","right":"receive","low":12,"high":15,"source":"回流估计，待复核"}]}}'

curl -s -X POST "$B/folios/split-chime-relay/hold" -H 'Content-Type: application/json' \
  -d '{"expected":1,"kind":"calibrations","id":"near-anchor","hold":true}'
curl -s -X POST "$B/folios/split-chime-relay/hold" -H 'Content-Type: application/json' \
  -d '{"expected":2,"kind":"calibrations","id":"far-anchor","hold":true}'
curl -s "$B/folios/split-chime-relay/pair?left=send&right=receive&revision=3"
# 预期：{"min":12,"max":15,"status":"before"}，且 timeline 中两事件 min=max=null（无绝对时间锚）

curl -s -X POST "$B/folios/split-chime-relay/handoffs" -H 'Content-Type: application/json' \
  -d '{"revision":3,"memo":"编审专用前提版：仅采信转发方自报链路，两校时搁置，无绝对时间锚","pairs":[["send","receive"]]}' \
  | tee /tmp/relay-packet.json
# 预期 digest = d855a3e78c58260e005dac883dde79fd520bbfe86e87ca6a17d180b8c0fbc900
```

## 8. 独立实例离线复算（另一个临时库，不写入事故事实）

```sh
DB2="$(mktemp -d)/recipient.sqlite3"
python3 -m relayrift --data "$DB2" --port 8978
# 另一终端：
curl -s -X POST http://127.0.0.1:8978/api/verify -H 'Content-Type: application/json' \
  --data @/tmp/site-packet.json    # 预期返回同一 digest，claims 为 [2,6] before
curl -s -X POST http://127.0.0.1:8978/api/verify -H 'Content-Type: application/json' \
  --data @/tmp/relay-packet.json   # 预期返回同一 digest，claims 为 [12,15] before
curl -s http://127.0.0.1:8978/api/folios   # 预期 []：验收端不写入事故事实
# 任改 packet 中一个字符再 verify：预期 HTTP 400「交接件摘要不一致」
```

## 9. 复算判据汇总

| 检查点 | 预期 |
| --- | --- |
| 修订 1 timeline | conflict，负权环 total = −6 |
| 修订 1 封存 | HTTP 400 拒绝 |
| 修订 2/4 pair(send, receive) | min=2, max=6, status=before |
| 修订 3（恢复搁置） | conflict，同一环 total=−6 |
| 转发方版本修订 3 pair | min=12, max=15, status=before；事件绝对范围无界 |
| 两份交接件 verify | 摘要逐字节一致；验收端 folios 为空；篡改被 400 拒绝 |
| 重复重放 `replay_notice.py` | 两个 digest 每次相同（规范化编码保证） |
