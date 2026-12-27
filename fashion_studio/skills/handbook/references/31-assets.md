# 素材库手册

操作 skill：`asset_library`。接到画布：`canvas_edit` + `30-canvas-ops.md`。

## 何时用

- 「库里那张白裙」「按标签找参考」「给素材改名/换组」
- 要把已有素材挂到生成节点，但还没有 `asset_id`

## 字段

| 字段 | 含义 |
|------|------|
| `id` | `asset_id`，挂节点用这个 |
| `title` | 显示名；重命名只改它 |
| `filename` | 磁盘文件名，不要当显示名改 |
| `tags` | 字符串数组。Look 批量产出会自动带 `look1`/`look2`…（1-based，等于 `generation.lookIndex + 1`）。画布生成/处理产物还会带**画布名**标签（`generation.canvasTag`，改名会联动） |
| `group_id` / `group_name` | 自建分组；`0`=未分组。生成/处理产物默认进「画布产物」，用户可再换组 |
| `media_kind` | `image` \| `video` \| `audio` |
| `source` | upload / ai_generated / import / … |
| `ai_metadata.generation` | `prompt` / `lookIndex` / `nodeType` / `canvasId` / `canvasTag` / params |
| `source_missing` | `true` 时源文件不可用，**不要挂节点** |

展示名 = `title`（空则回退 `filename`）。本机选图默认 `storage_mode=link`（只引用路径）。AI/工具产出为 `copy`（插件目录）。

## 工具顺序

1. `fashion_studio__list_groups`；可选 `list_asset_tags`。
2. `fashion_studio__query_assets`：`keyword`（title/文件名/标签/分组）/ `tag` / `group_id` / `media_kind` / `source`。按画布定位：`tag`=画布名，或读 `generation.canvasId`。翻页用 `offset`；列表浏览用 `summary=true`（省略 `ai_metadata`，详情再 `get_asset`）。
3. 一条详情：`get_asset(id)`。对齐 looks 时读 `ai_metadata.generation`。
4. 整理：`update_asset` `{id,title}` / `{id,tags:[…]}`（整表替换标签）/ `{id,group_id}`；`create_group`；`insert_asset`（可带 title/tags，会话附件进 `uploads/`）。参考图材质不够清：`asset_crop`（`asset_id` + 规一化 `x,y,w,h`，0–1）截局部并本地放大，得到新 `asset_id`，再按上表挂节点。不要点页面裁切。
5. 删除：`delete_asset` 进垃圾桶；`restore_asset` / `purge_asset` / `purge_trash_assets`。purge 不删 link 原文件。

不要把整库 raw 列表塞进回复。禁止臆造 `asset_id`。

## 接到画布

| 节点 | 挂法 |
|------|------|
| `batchLook` | patch `refAssetIds` |
| `batchMultiLook` | patch `lookRefAssetIds` |
| 其它 | `mediaInput` + `connect` |

用户从库点「发送AI」：正文已有 `asset_id` 与 `title`，直接用。写 prompt 可写「图1 是『白裙正面』」，token 仍以 `incomingMedia` 为准。

用已生成图对齐 multi-look：`query_assets(source=ai_generated)` → 读 `prompt`/`lookIndex` → 节点已有正确 lookRef 则只 patch `looks[i]`。

按任务行找产物：`fashion_studio__query_tasks` → `output_asset_ids` → `get_asset`。召回/缺文件见 `33-runtime.md`。

## 案例

- 「找白裙正面」→ `query_assets(keyword="白裙", tag="正面")` → 把 id 挂到 `aiGenerate` 上游
- 「衣服材质看不清」→ `get_asset` 看图 → `asset_crop` 截纹理区 → 新 id 当参考挂节点
- 「这张改名叫春夏主图并打标」→ `update_asset`
- 「这张画布产出的图」→ `query_assets(tag="画布名")` 或筛 `generation.canvasId`
- 「生成结果当 look B 参考」→ 用 ai_generated 的 id 写 `lookRefAssetIds[1]`
