# r005 采集段扩展 · 值班台走查记录

- 值班台：`http://127.0.0.1:8976`
- 独立接班实例：`http://127.0.0.1:8977`
- 生成时间：2026-12-05 20:37:23

### 0. 入口
- `GET /api/ready` → `ready`
- `GET /api/demos` → night-arc, split-chime, back-jump, segment-arrival, segment-ambiguous

## 1. 旧卷导入、历史查询与旧交接件独立复验

| 事项 | 结果 |
| --- | --- |
| 旧卷 `examples/night-arc.json` 导入 | 修订 1，快照与基线封存件逐键一致 |
| 历史时序 `queue` | `(995, 1014)`（基线期望值 (995,1014)） |
| 旧交接件摘要 | `2afcdd02272a279f…`（format relayrift-handoff/1） |
| 旧结论 `queue → degrade` | `before [9,15]`，值班台与独立实例复算一致 |
| 接班库 `GET /api/folios` | 空（复验不写入事实） |

## 2. 同一钟域两条本地 840、序号分居跳变两侧（back-jump）

归段判定（`GET /api/folios/back-jump/segments`）：

| 事件 | 采集序号 | 归段 | 依据 |
| --- | --- | --- | --- |
| 跳变后首条过车打点 · 本机 840 ms `tap-new` | 20 | 跳变新段 | seq=20 ≥ J=20（起始序号观测归新段） |
| 跳变前过车打点 · 本机 840 ms `tap-old` | 12 | 跳变前段 | seq=12 < J=20 |

双 840 事件对照 `tap-old → tap-new`（时差 = 右 − 左）：
- 参与全部约束：**before，[6000, 9000] ms**
- 上界证明（紧界 9000）：`event/tap-old` → `event/tap-new` 上界 9000（links/cross-840-order）
- 下界证明（反向紧界 -6000）：`event/tap-new` → `event/tap-old` 上界 -6000（links/cross-840-order）
- 端点段定位：left=跳变前段（seg/gantry/pre）；right=跳变新段（seg/gantry/post）
- 搁置 `links/cross-840-order` 后：`open [-10000, 10000]`；恢复后回到 `before [6000,9000]`。
- 已封存交接件 `b0e178a804583e29…`，独立实例 `http://127.0.0.1:8977` 复验通过。

## 3. 追加材料：跳变证据与迟到事件乱序送达的归段判定

追加批次（数组送达顺序刻意与序号不一致）归段结果：

| 事件 | 送达批次顺序 | 采集序号 | 归段 |
| --- | --- | --- | --- |
| `late-post-44` 迟到回传 · 新段过件 | 第 1 个 | 44 | 跳变新段 |
| `backlog-pre-37` 断连积压补传 · 跳变前扫描 | 第 2 个 | 37 | 跳变前段 |
| `late-post-41` 迟到回传 · 新段首条 | 第 3 个 | 41 | 跳变新段 |

- 修订 2 提示：校时「line-anchor」（首次校时回执（登记时尚无跳变证据，未标明约束段））引用了发生向后跳变的钟域「分拣线采集器」，但没有标明它约束的采集段。
- 现场提示：请在证据清单搁置该条，并用新证据编号补交校时：端点保留钟域标识，另加 left_segment 或 right_segment 为 pre（跳变前段，seq<J）或 post（跳变新段，seq≥J）；未归段前该证据不参与时差求界。
- 按提示搁置 `calibrations/line-anchor` 后生成修订 3，`/segments` 提示为空；关键对仍为 `before [1500,1896]`。
- 关键对上界证明（时差来源定位到段）：
  - `event/backlog-pre-37` → `seg/line/pre`，上界 -699，来源 `event/backlog-pre-37`
  - `seg/line/pre` → `seg/line/post`，上界 2500，来源 `calibrations/line-jump-sync`
  - `seg/line/post` → `event/late-post-41`，上界 95，来源 `event/late-post-41`
- 关键对下界证明：
  - `event/late-post-41` → `event/backlog-pre-37`，上界 -1500，来源 `links/backlog-correlation`
- 修订对照 1→3：旧修订中 `backlog-pre-37`/`late-post-41` 为「缺少事件」，新修订 `before [1500, 1896]`；新增证据：calibrations/line-jump-sync, calibrations/line-post-anchor, calibrations/line-pre-anchor, events/backlog-pre-37, events/late-post-41, events/late-post-44, jumps/line-resync, links/backlog-correlation；搁置：calibrations/line-anchor。

## 4. 材料不足 / 归属歧义的现场提示（segment-ambiguous）

| 提示码 | 面向现场同事的处置建议 |
| --- | --- |
| `event-seq-missing` | 请回 拆装工位采集器 主机的采集日志核对该观测的采集序号（跳变起始序号 J=40：seq<J 归前段，seq≥J 归新段，J 本身归新段）；然后以新事件编号补交带 seq 的观测并附链路，原事件保留为未归段记录。 |
| `calibration-segment-missing` | 请在证据清单搁置该条，并用新证据编号补交校时：端点保留钟域标识，另加 left_segment 或 right_segment 为 pre（跳变前段，seq<J）或 post（跳变新段，seq≥J）；未归段前该证据不参与时差求界。 |

- 对照 `probe-a`（seq 12，pre）→ `probe-b`（缺 seq，未判定）：`open`，`attribution=unresolved`，不输出虚假先后。

## 5. 结论

全部端到端断言通过：旧卷与基线封存交接件兼容；双 840 记录由跨段链路约束出 `before [6000,9000]`；追加材料按采集序号完成乱序归段，时差证明可定位到 `seg/line/pre → seg/line/post`；歧义材料给出可操作提示；新封存交接件可在独立实例复算。
