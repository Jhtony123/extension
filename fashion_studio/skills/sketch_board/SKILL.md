---
name: sketch_board
description: >-
  在印象画布上用 DSL 画 2D 线稿：写 sketchDsl（折线/矩形/椭圆），授权后 canvas_run_node 栅格化（对齐白模 latch）。
  用户说「画个线稿」「2D 画板」「草图接到生图」时使用。
---

# 画板线稿（sketch_board）

## 何时使用

- 用户要搭 **2D 线稿 / 草图画板**，作为下游生成节点的 **图1 参考**。
- 会话已激活本插件（`/ext:fashion_studio`）。
- **不要**代点「生成图片」。写完 `sketchDsl` 后，人类授权出线稿走 skill `node_run`（`canvas_run_node`）。**不要**因此自动出成片。
- 3D 灰盒场景走 skill `white_model`（`whiteModelMotion`），不要用本节点。

对外 skill 名：`ext_fashion_studio__sketch_board`（origin=`extension`）。

手册分册（案例/接生图）：`ext_fashion_studio__handbook` → `references/26-sketch-board.md`。DSL 与禁区以本文件为准。

## 产品契约

- 坐标 **0..1**，原点左上。`at`/`size` 用数组；`{x,y}`、`{w,h}` 和平铺 `x,y,w,h` 也会被收成数组。`width` 是 1024 短边基准像素（`stroke` 同义）。
- 手绘层由用户在编辑器里画；主脑 patch `sketchDsl` **不会擦掉**用户笔迹。
- 画幅：`1:1` / `4:3` / `3:4` / `16:9` / `9:16`。
- 导出：`resolution`=`720P`/`1K`/`2K`/`4K`（短边、保持画幅）；`alpha` 带通道透明底，否则填充 `background`。
- 编辑器：滚轮对指针处放大并切手型；手型拖拽画布（空格暂切手型）；撤回/重做只对手绘。主脑不操作视图。
- 右侧只有一个媒体「+」。点「生成图片」把线稿写到本节点 `resultUrl`；若还没有下游，会生成 `mediaOutput` 载体（对齐白模）。不要自动创建 `aiGenerate`。

## 工具顺序

1. 画布确认走 `canvas_edit`：先 `canvas_current`，`none_mounted` 再 `query_canvases`。
2. 没有 `sketchBoard`：先说明要建该节点，**确认后再** `fashion_studio__canvas_add_node`（`type=sketchBoard`）。已有则问写进哪一个。
3. `fashion_studio__canvas_get_node` 看 schema。
4. **只 patch `sketchDsl`**（对象）。可选再写 `ratio` / `resolution` / `alpha` / `background`。
5. 人类授权出线稿：`canvas_run_node`。要接到成片：用用户点名的 RunningHub 或 Comfy，`canvas_connect(kind=media, source=画板, target=该引擎)`。不要默认加内置图像节点。成片另走 `generate_run`。

## sketchDsl 示例

```json
{
  "ratio": "1:1",
  "background": "#ffffff",
  "strokes": [
    { "op": "rect", "at": [0.2, 0.15], "size": [0.6, 0.7], "color": "#111111", "width": 2 },
    { "op": "ellipse", "at": [0.5, 0.38], "rx": 0.12, "ry": 0.12, "color": "#111111", "width": 2 },
    { "op": "line", "from": [0.5, 0.5], "to": [0.5, 0.78], "color": "#111111", "width": 2 }
  ]
}
```

- `op`：`path`（`points` 至少 2 点）/ `line`（`from`/`to`）/ `rect`（`at`+`size`）/ `ellipse`（`at`+`rx`+`ry`）。
- 颜色 `#rrggbb`。未知 op 会被拒绝。

## 下游 prompt（节点默认已带，勿删）

`图1 是线稿：保持构图、轮廓与透视，补全材质、光影与细节；不要把线稿当最终画风。`

## 规则

- 主脑 **只写 `sketchDsl`**，不要手拼 `strokes` / `dslStrokes`。
- **禁止**代点「生成图片」。授权后 `canvas_run_node`。禁止因此自动 `startJob` 出成片。
- 写其它生成节点提示词时，素材 token 必须用 `canvas_get_node` 返回的 `incomingMedia[].token`（`图1`/`视频1`/`音频1`），禁止 `image1`/`video1`。
