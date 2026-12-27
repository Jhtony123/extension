# 画板线稿（`sketchBoard`）

2D 线稿。坐标 **0..1**，原点左上。主脑写 `sketchDsl`；用户手绘层**不会**被 patch 擦掉。授权后 `canvas_run_node` 栅格化到 `resultUrl`。

操作 skill：`sketch_board`。接到成片走 `canvas_edit` + 用户点名的 RH 或 Comfy，不要默认读 `20-generate-qwen.md`。

## 何时用

- 「画个线稿」「草图构图」「2D 画板接到生图」
- 只要轮廓/透视，材质交给下游已点名的引擎

不要用：3D 站位/运镜（`whiteModelMotion`）；直接当最终成片（线稿是参考，不是成图）。

## 主脑只做

1. 确认画布 → 确认 `sketchBoard`。
2. `canvas_add_node(type=sketchBoard)`。
3. **只 patch `sketchDsl`**。可选 `ratio` / `resolution` / `alpha` / `background`。
4. 接到成片：用用户点名的 RunningHub 或 Comfy，`connect(kind=media, source=画板, target=该引擎)`。不要默认 `aiGenerate`。不要自动出成片。
5. 授权出线稿：`canvas_run_node`（若无下游会出 `mediaOutput` 载体）。禁止点按钮 / `startJob`。

`op`：`path`（`points`≥2）/ `line` / `rect`（`at`+`size`）/ `ellipse`（`at`+`rx`+`ry`）。颜色 `#rrggbb`。画幅：`1:1` `4:3` `3:4` `16:9` `9:16`。导出短边：`720P` `1K` `2K` `4K`。

下游默认句勿删：`图1 是线稿：保持构图、轮廓与透视，补全材质、光影与细节；不要把线稿当最终画风。`

## 案例

### A. 站立模特外轮廓（1:1）

```json
{
  "ratio": "1:1",
  "background": "#ffffff",
  "strokes": [
    { "op": "rect", "at": [0.28, 0.12], "size": [0.44, 0.78], "color": "#111111", "width": 2 },
    { "op": "ellipse", "at": [0.5, 0.22], "rx": 0.08, "ry": 0.1, "color": "#111111", "width": 2 },
    { "op": "line", "from": [0.5, 0.32], "to": [0.5, 0.62], "color": "#111111", "width": 2 }
  ]
}
```

生图 prompt 补面料与颜色，保留默认线稿句。`at`/`size` 用数组；`{x,y}`、`{w,h}` 和平铺 `x,y,w,h` 会收成数组。

### B. 横版分镜框

`ratio=16:9`，用 `rect` 画左右两个画框，再 `line` 画地平线。接到用户点名的引擎（先 `canvas_run_node` 出线稿）。

### C. 用户已手绘，只要改导出

只 patch `resolution`/`alpha`/`background`，**不要**重写 `sketchDsl.strokes` 除非用户要改几何。

## 禁止

- 手拼 `strokes` / `dslStrokes` 旁路（必须包在 `sketchDsl` 里）
- 代点「生成图片」
- 把线稿节点当成 `whiteModelMotion`
