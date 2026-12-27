---
name: asset_library
description: >-
  查询、整理印象画布素材库：读资产名称/分组/标签/生成 provenance，重命名、打标、换组、增删。
  用户说「库里那张白裙」「按标签找参考图」「给素材改名」或要把已有素材接到生成节点时使用。
---

# 印象画布 — 素材库（asset_library）

## 何时使用

- 用户提到**已有素材**、参考图/视频/音频、某**分组**、某**标签**、或要**改名/整理库**。
- 要把库里的资产接到生图 / 生视频 / batchLook / 提示词时，先用本 skill 定位 `asset_id`，再走 `canvas_edit`（先确认画布与节点，再挂素材）。
- 会话已激活本插件（`/ext:fashion_studio`）。

对外 skill 名：`ext_fashion_studio__asset_library`（origin=`extension`）。

手册分册：`ext_fashion_studio__handbook` → `references/31-assets.md`。接到画布后走 `canvas_edit`。

## 资产字段（必读）

每条素材有：

| 字段 | 含义 |
|------|------|
| `id` | `asset_id`，挂节点用这个 |
| `title` | **显示名**（人类/主脑都用这个；重命名只改它） |
| `filename` | 磁盘文件名，不要当显示名改 |
| `tags` | 字符串数组（存在 `ai_metadata.tags`）。生成/处理产物自动带画布名（`generation.canvasTag`，改名联动）；Look 产出另带 `lookN` |
| `group_id` / `group_name` | 自建分组。生成/处理产物默认「画布产物」 |
| `media_kind` | `image` \| `video` \| `audio` |
| `source` | upload / ai_generated / import / … |
| `ai_metadata.generation` | 生成 provenance：`prompt` / `lookIndex` / `nodeType` / `canvasId` / `canvasTag` / params |

展示名 = `title`（空则回退 `filename`）。`query_assets` 已回填 title。

## 工具顺序

1. **先看分组与标签面**：`fashion_studio__list_groups`；可选 `fashion_studio__list_asset_tags`。
2. **搜索**：`fashion_studio__query_assets`
   - `keyword`：匹配 title / filename / 路径 / 标签文本 / 分组名
   - `tag`：精确标签（画布名、`look1` 等）
   - `group_id`、`media_kind`、`source`
3. **一条的完整信息**：`fashion_studio__get_asset`（`id`）。需要对齐 looks / 复用原提示词时读 `ai_metadata.generation`。
4. **整理**
   - 改名：`fashion_studio__update_asset` `{ id, title }`（工具忽略 `filename`；不要改 file_path）
   - 打标：`{ id, tags: ["白裙","正面"] }`（整表替换该资产标签）
   - 换组：`{ id, group_id }`；`group_id=0` 表示未分组
   - 新建分组：`fashion_studio__create_group`
   - 入库：`fashion_studio__insert_asset`（可带 `title`、`tags`）。会话附件会拷进 `uploads/`。
   - 材质细节不够清：`fashion_studio__asset_crop`（`asset_id` + 规一化 `x,y,w,h`）。本地裁切放大后得到**新** `asset_id`，再挂节点。不要点页面裁切，不要 `start_job`。
   - 删除：`delete_asset` 进垃圾桶；恢复 / 彻底删用 restore / purge。
5. **接到画布**（改用 skill `canvas_edit`，用上面查到的 `asset_id`）
   - `batchLook`（各 look **共用**参考）：`canvas_patch_node` 写 `refAssetIds`。
   - `batchMultiLook`（每 look **可不同**参考）：写 `lookRefAssetIds`（与 `looks` 对齐，一行 CSV）。
   - 不要给这两个节点外挂 mediaInput。选哪种节点见 skill `canvas_edit`「两个 Look 节点怎么选」。
   - Look 只连一台已确认的生成引擎，一台引擎只接一个 Look。素材写 Look 栏，不要外挂 mediaInput。
   - 其它生成/工具节点：`canvas_add_node(type=mediaInput, asset_id)` → `connect_to`。不要写 `mediaAssetIds`。
   - 写 prompt 必须用 `图1`/`视频1`/`音频1`，与 `incomingMedia[].token` 对齐。可在说明里写「图1 是『白裙正面』」。
   - 用户从库点「发送AI」时正文已有 `asset_id`、`title` 和 `library=/agent/extensions/fashion_studio/library?asset_id=`。正文里的 `file_path` 是可打开的绝对路径。有 Composer 附件就**直接做图像识别**；没有附件则用 `asset_id` 调 `get_asset`，打开返回的 `resolved_path`（或已是绝对路径的 `file_path`）。不要打开 `link/` 开头的库内键。挂节点用正文里的 `asset_id`，不要再 `insert_asset` 会话附件。

## 规则

- 禁止臆造 `asset_id`。先 query/get。
- 不要把整库 raw 列表塞进回复；用 keyword/tag/group 收窄后再读详情。
- 不要代点生成 / `startJob`。
- `source_missing=true` 时说明源文件不可用，不要挂到节点。
