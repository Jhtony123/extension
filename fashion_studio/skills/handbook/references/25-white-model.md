# 白模灰盒（`whiteModelMotion`）

3D 灰盒 previz：积木/模具库/关键帧运镜。产物是参考视频，交给用户点名的视频引擎继承**镜头与站位**，不继承灰模材质。不要默认接内置视频节点。

操作 skill：`white_model`（DSL 字段与禁区以它为准）。本分册补案例与接法。画布确认走 `canvas_edit`。

## 何时用

- 「T 台白模」「镜头从正面推到侧面」「搭个灰盒给视频当运镜参考」
- 用户要控制机位/人物位移，而不是只写运镜形容词

不要用：2D 线稿（`sketchBoard`）；只要运镜词（`videoMotion`）；旧字段 `scenePreset` / `motion` / 手拼 `scene.boxes`。

## 主脑只做

1. 确认画布 → 确认要建/写入哪个 `whiteModelMotion`。
2. `canvas_add_node(type=whiteModelMotion)`。
3. **只 patch `sceneDsl`**（对象或 JSON 字符串）。可选：`durationSec` `fps` `ratio` `resolution`（`720p`/`1080p`/`4k`）`promptText`。
4. 需要生视频：加用户点名的 RunningHub 或 Comfy，`connect(kind=media, source=白模, target=该引擎)`。不要默认 `aiVideoGenerate`。只有接到那个内置节点时，前端才会切 `mode=reference` 并写入 `视频1` 句。
5. 授权后 `canvas_run_node` 录白模（画布须已打开），再对视频节点 `canvas_run_generate`。禁止点按钮 / `startJob`。

单位 **1=1 米，Y-up**。`at` 是脚底。硬地板统一水平；山丘/洼地用 `terrain.stamps`（`hill`/`crater`/`flatten`）。不要手拼 `scene.terrain.heights` 或 `scene.boxes`。

`figure`：`stand`/`walk`/`sit`/`run`/`point`/`handsUp`/`lean`/`crouch`，或模具 id（`human-stand`、`prop-chair`、`block-cube1m`）。`prim`：`box|sphere|cylinder|capsule|wedge|cone|torus`。

## 案例

### A. 12 米 T 台、镜头绕到侧面

```json
{
  "units": "m",
  "objects": [
    { "id": "hero", "figure": "walk", "at": [0, 0, 4], "yaw": 180 },
    { "id": "runway", "prim": "box", "size": [2, 0.1, 12], "at": [0, 0, 0] }
  ],
  "camera": {
    "fps": 30,
    "durationSec": 6,
    "keys": [
      { "t": 0, "pos": [0, 1.5, 8], "look": [0, 1.4, 4] },
      { "t": 1, "pos": [4, 1.6, 2], "look": [0, 1.4, 0] }
    ]
  }
}
```

再挂一张服装 `mediaInput` 到视频节点：`身份与服装以图1 为准。` `at` / `size` / `pos` / `look` 用 `[x,y,z]` 米；`{x,y,z}` 同样合法。

### B. 户外坡地站位

`terrain.stamps` 加 `hill`；人物 `at` 会叠在地形高度上。不要手改 heights 网格。

### C. 已有白模节点只改运镜

`canvas_get_node` → 只 patch `sceneDsl.camera.keys`（整份 sceneDsl 对象一次性写回，勿只丢 keys 丢掉 objects）。用户已搭的体块不要无故删。

## 禁止

- 代点「生成白模视频」/ 录制 / `startJob`
- 手拼 `scene` / `anim` / `dsl` 旁路字段
- 演进 `videoMotion` 当 3D
- 下游 prompt 改成「继承灰模线框」
