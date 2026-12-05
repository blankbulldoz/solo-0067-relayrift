# 旧版封存交接件兼容物证

`handoff-night-arc-r1-baseline.json` 是 r005 采集段扩展**之前**的基线代码
（提交 `18b2ca4 feat: initialize solo-0067-relayrift baseline`）生成的
`relayrift-handoff/1` 交接件：

- 旧卷：`examples/night-arc.json`（「北廊写入抖动」，四类事实、无采集段字段）；
- 封存修订：修订 1；说明：`r005 兼容性基线：由初始基线代码（提交 18b2ca4）封存的旧版交接件`；
- 所选事件对：`[["queue", "degrade"]]`；
- 内容摘要：`2afcdd02272a279f8f368238c061f3229ac4244c7f04a415c0f24038ee4ed38d`；
- 复算结论：`queue → degrade` = `before`，时差 `[9, 15]` ms，证明路径只经过
  `event/queue ↔ clock/commit ↔ event/degrade`。

## 复现生成

```sh
python3 tools/make_legacy_fixture.py
```

生成器使用仓库当前 `relayrift` 包在临时 SQLite 库中导入旧卷并调用 `review.handoff.seal`，
输出确定性 JSON（规范编码 + SHA-256 摘要）。注意：该物证必须由**基线语义**产生；
r005 的段扩展对旧形状事实保持逐键、逐边、逐结论不变，因此用扩展后的代码重新运行
`tools/make_legacy_fixture.py` 也会得到同一摘要（扩展仅在出现 `jumps` 或段标记时激活）。

## 兼容核验

- 自动化：`python3 -m relayrift.inspection legacy`
  （HTTP 入口导入旧卷 → 比对修订 1 快照与件内快照 → 本实例 `POST /api/verify` →
  独立临时实例复验 → 确认复验不写入事故事实）。
- 手工：启动值班台后
  `curl -s -X POST http://127.0.0.1:8976/api/verify -H 'Content-Type: application/json' \
    --data @fixtures/legacy/handoff-night-arc-r1-baseline.json`。

该文件是合成数据，不含真实事故信息。
