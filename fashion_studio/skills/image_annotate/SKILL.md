---
name: image_annotate
description: >-
  在印象画布已有图像上用 DSL 圈选/写字（annotateDsl），并默认做完二次局部改：烧进像素、新建生图节点、提交生成。
  用户说「圈一下领口」「把红框改成圆领」「标注后重绘」时使用。人类明确禁止时才停在中途。
---

# 图像标注 DSL（image_annotate）

## 何时使用

- 用户要在**已生成 / 已有**的图上圈选区域、写修改说明，再二次生图。
- 会话已激活本插件（`/ext:fashion_studio`）。
- **默认做完全程**（写 DSL → 烧图 → 新建 `aiGenerate` → `connect(kind=media)` → 提交生成），除非人类明确禁止。
- 线稿构图走 skill `sketch_board`；3D 灰盒走 `white_model`。本 skill 是叠在照片上的圈选，不是画板。
- **不要**用本工具去跑 Look / Comfy / RH / 内置视频节点的授权生成（那是 skill `generate_run`），也不要代点白模录制、画板「生成图片」。

对外 skill 名：`ext_fashion_studio__image_annotate`（origin=`extension`）。

手册分册：`ext_fashion_studio__handbook` → `references/27-annotate-dsl.md`。

## 产品契约

- 坐标 **0..1**，原点左上（与 `sketchDsl` 相同）。相对整张图，不是节点卡片。
- 可写节点：`aiGenerate` / `mediaInput` / `mediaOutput` / `comfyui` / `runninghub` / `resize` / `combine` / `gridCrop` / `gridEditor` / `framePair` / `kind=generate` 自定义节点。节点上须已有图。
- 默认调用 `fashion_studio__canvas_annotate_redraw`。`apply` / `redraw` / `run` 都默认 true。
- 应用后 `marks` 清空，`note` 可保留。patch 不会擦掉灯箱里未保存的人手笔迹。
- 禁止点页面上的 `fs-gen-run` / `fs-annotate-apply`（那是 page_assist G-A11）。本链路走 MCP，不是代点按钮。

## 人类禁止时才停

| 人类说了 | 怎么调 |
|----------|--------|
| （默认 / 「改完出图」「重绘」） | `canvas_annotate_redraw`（三开关都 true） |
| 「先别生成 / 先给我看节点」 | `run=false`（仍烧图并新建生图节点） |
| 「不要新建节点 / 只改这张」 | `redraw=false`（只烧图） |
| 「只圈不改 / 先别应用 / 先给我看圈」 | `apply=false`（只写 overlay；不要 redraw/run） |

不要因为生成授权门而停在圈选。本链路默认做完；其它生成走 skill `generate_run`。白模 / 画板 / 工具走 skill `node_run`。

## 工具顺序

1. 画布与节点先走 skill `canvas_edit`：确认画布 → `canvas_get_graph` → 确认要写的图像节点（用户 cite 了节点视为已确认）。
2. `fashion_studio__canvas_get_node` 确认已有 `resultUrl` / `assetId` / 预览。没图就先让用户生成或挂素材。
3. **默认一次** `fashion_studio__canvas_annotate_redraw`（`canvas_id` + `node_id` + `annotateDsl` + 可选 `prompt` 补用户的改法）。
4. 只要 overlay、不烧图：`canvas_patch_node` 只写 `annotateDsl`，或 `canvas_annotate_redraw(apply=false)`。
5. 圈已经写上、只要烧图：`canvas_apply_annotate`。生图节点已经建好、只要开火：`canvas_run_generate`。

## annotateDsl 示例

```json
{
  "note": "只把领口改成圆领，其余不动",
  "marks": [
    { "op": "rect", "at": [0.32, 0.08], "size": [0.36, 0.18], "color": "#f43f5e", "text": "圆领" },
    { "op": "ellipse", "at": [0.72, 0.55], "rx": 0.08, "ry": 0.1, "color": "#22d3ee" },
    { "op": "text", "at": [0.32, 0.05], "text": "改圆领", "color": "#f43f5e" }
  ]
}
```

- `op`：`path`（`points`≥2）/ `line`（`from`/`to`）/ `rect`（`at`+`size`）/ `ellipse`（`at`+`rx`+`ry`）/ `text`（`at`+`text`）。
- `at` / `size` 用 `[x,y]` / `[w,h]`。`{x,y}`、`{w,h}`、`{width,height}` 和平铺 `x,y,w,h` 也会被收成数组。`stroke`=`width`；文字的 `size`=`fontSize`。
- `apply` / `redraw` / `run` 是 `canvas_annotate_redraw` 的参数，不要写进 `annotateDsl`。
- 要改的区域用 `#f43f5e`；仅提示用 `#22d3ee`。`width` / `fontSize` 按 1024 短边像素。
- 未知 op 会被拒绝。`marks` 最多 32 条。先 `get_node` 再整份写回，不要无故丢掉已有 marks。

## 下游 prompt（写在新生图节点，勿写进源节点）

`图1 上的圈选与文字是局部修改指示：只改标注区域，其余构图、身份、服装与背景保持不变。`

再拼上 `note` 与用户的具体要求。`canvas_annotate_redraw` 会自动写这句；`prompt` 参数只补用户原话。

## 规则

- 主脑 **用 DSL 定位**，不要手拼像素坐标或改 `resultUrl` 冒充标注。
- **默认做完**烧图 / 新建生图 / 提交。只有人类明确禁止时才把 `apply` / `redraw` / `run` 关掉。
- **不要**对 Look / Comfy / RH / 内置视频节点 / 白模 / 画板调用 `canvas_run_generate`。
- 未确认节点不要写。没有图的节点不要空写圈选。
- 裁切/分割线仍由人在灯箱拉；不要用本 DSL 表达 hcut/vcut。
