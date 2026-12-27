---
name: white_model
description: >-
  在印象画布上用自然语言搭白模灰盒 previz：写 sceneDsl（积木/模具库/关键帧运镜），授权后 canvas_run_node 闩锁录制（画布须已打开）。
  用户说「T台白模」「镜头从正面推到侧面」「搭个灰盒场景给视频生成当运镜参考」时使用。
---

# 白模灰盒 previz（white_model）

## 何时使用

- 用户要搭 **Blender 式灰盒场景**、运镜、人物站位，作为下游视频引擎的 **镜头参考视频**。
- 会话已激活本插件（`/ext:fashion_studio`）。
- **不要**代点「生成白模视频」。写完 `sceneDsl` 后，人类授权录制走 skill `node_run`（`canvas_run_node`）。画布须已打开，否则返回 `open_hash`。**不要** `startJob` 跑成片。

对外 skill 名：`ext_fashion_studio__white_model`（origin=`extension`）。

手册分册：`ext_fashion_studio__handbook` → `references/25-white-model.md`。DSL 与禁区以本文件为准。

## 产品契约

- 单位 **1 = 1 米，Y-up**。`at` 是脚底/底座；会叠在地形高度上。`size` / `pos` / `look` 也是米；`yaw` 为度；`t` 为 0..1。
- 硬地板是统一水平基准。山丘/洼地用 `terrain.stamps`（`hill` / `crater` / `flatten`）。不要手拼 `scene.terrain.heights`。
- 灰盒 previz **只控制镜头路径与体块站位**。身份、服装、场地由其它参考图提供。
- 旧节点不兼容：不要写 `scenePreset` / `motion` / 手拼 `scene.boxes`。

## 工具顺序

1. 画布确认走 `canvas_edit`：先 `canvas_current`，`none_mounted` 再 `query_canvases`。
2. 没有 `whiteModelMotion`：先说明要建该节点，**确认后再** `fashion_studio__canvas_add_node`（`type=whiteModelMotion`）。已有则问写进哪一个。
3. `fashion_studio__canvas_get_node` 看 schema。
4. **只 patch `sceneDsl`**（对象或 JSON 字符串）。可选再写 `durationSec` / `fps` / `ratio` / `resolution`（`720p`/`1080p`/`4k`）/ `promptText`。
5. 需要接到视频生成：加用户点名的 RunningHub 或 Comfy，再 `canvas_connect`（`kind=media`，source=白模，target=该引擎）。不要默认加内置视频节点。人类授权录制：`canvas_run_node`（白模）。成片再 `generate_run`。

## sceneDsl 示例

```json
{
  "units": "m",
  "objects": [
    { "id": "hero", "figure": "stand", "at": [0, 0, 0], "yaw": 0 },
    { "id": "runway", "prim": "box", "size": [2, 0.1, 12], "at": [0, 0, 0] }
  ],
  "terrain": {
    "size": 32,
    "stamps": [{ "kind": "hill", "at": [0, 0], "radius": 4, "height": 1.5 }]
  },
  "camera": {
    "fps": 30,
    "durationSec": 6,
    "keys": [
      { "t": 0, "pos": [4, 1.6, 8], "look": [0, 1.4, 0] },
      { "t": 1, "pos": [-2, 1.6, -4], "look": [0, 1.4, 0] }
    ]
  }
}
```

- `at` / `size` / `pos` / `look` 用 `[x,y,z]` 米。`{x,y,z}` 也会被收下。地形 stamp 的 `at` 是 `[x,z]`，也接受 `{x,z}`。
- `figure`：`stand` / `walk` / `sit` / `run` / `point` / `handsUp` / `lean` / `crouch`，或模具库 id（如 `human-stand`、`prop-chair`、`block-cube1m`）。
- `prim`：`box|sphere|cylinder|capsule|wedge|cone|torus`。
- 未知 figure/prim 或尺寸过小会被拒绝；改合法值再 patch。

## 下游 prompt（节点默认已带，勿删）

`视频1 是灰盒 previz：只继承镜头路径、取景、体块站位与角色位移；不要继承灰模材质、线框或网格地面。身份、服装与场地以其它参考图为准。`

## 规则

- 主脑 **只写 `sceneDsl`**，不要手拼 `scene` / `anim`。
- **禁止**代点录制。授权后 `canvas_run_node`。禁止对成片引擎 `startJob`。
- 不要演进 `videoMotion`（那是运镜词库，不是 3D 场景）。
