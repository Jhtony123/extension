# 图像标注 DSL（`annotateDsl`）

叠在已有图像上的圈选/文字。坐标 **0..1**，原点左上。主脑用 DSL 定位，并**默认做完全程**（烧进像素 → 新建生图节点 → 提交），除非人类明确禁止。

操作 skill：`image_annotate`。画布确认走 `canvas_edit`。收口工具：`canvas_annotate_redraw`。

## 何时用

- 「圈一下领口」「红框改成圆领」「标注后新建生图节点 / 重绘」。
- 节点上已有图（生成结果或素材）。没图先生成 / 挂 `mediaInput`。

不要用本字段：画 2D 线稿（`sketchBoard`）、搭 3D 灰盒（`whiteModelMotion`）。Look / Comfy / RH / 内置视频节点的授权生成走 skill `generate_run`，不要用本工具。

## 可写节点

`aiGenerate` `mediaInput` `mediaOutput` `comfyui` `runninghub` `resize` `combine` `gridCrop` `gridEditor` `framePair`，以及 `kind=generate` 的自定义节点。

## 工具顺序

1. `canvas_edit` 确认画布与节点。cite 了 `@ext:fashion_studio/node:…` 视为已确认。
2. `canvas_get_node` 看是否已有图。`canvas_get_graph` 默认带 `annotate_marks`（条数）/ `annotate_note`；全文 `include=annotateDsl`。
3. **默认** `canvas_annotate_redraw`（`apply`/`redraw`/`run` 默认 true）。
4. 人类说「只圈不改 / 先别应用」：`apply=false`。说「先别生成」：`run=false`。说「不要新建节点」：`redraw=false`。
5. 圈已在节点上、只要烧：`canvas_apply_annotate`。生图节点已建好、只要提交：`canvas_run_generate`。

## 示例

```json
{
  "note": "只把领口改成圆领，其余不动",
  "marks": [
    { "op": "rect", "at": [0.32, 0.08], "size": [0.36, 0.18], "color": "#f43f5e", "text": "圆领" }
  ]
}
```

`op`：`path` / `line` / `rect` / `ellipse` / `text`。未知 op 拒绝。最多 32 条。

坐标写法以数组为准。也接受 `at:{x,y}`、`size:{w,h}` 或 `{width,height}`，以及平铺 `x,y,w,h`。`stroke` 等于 `width`；文字上的 `size` 等于 `fontSize`。调用 `canvas_apply_annotate` / `canvas_annotate_redraw` 时不要把 `apply` 写进这份 JSON（烧图由工具完成；写进 JSON 再烧会报「没有可应用的标注」）。`canvas_patch_node` 才用 `annotateDsl.apply=true` 立刻烧图。

`canvas_patch_node` 的 `annotateDsl.apply=true` 也会立刻烧图（只 overlay 时不要带 apply）。

## 下游默认句（新生图节点，勿写进源节点 prompt）

`图1 上的圈选与文字是局部修改指示：只改标注区域，其余构图、身份、服装与背景保持不变。`

## 禁区

- 没图就写圈
- 用手拼 `resultUrl` 代替 DSL
- 用本 DSL 表达裁切线
- 把 `canvas_run_generate` 用到非 `aiGenerate`（Comfy / RH / 内置视频节点 / 白模 / 画板 / Look）
- 点页面生成按钮（G-A11）；本链路走 MCP
