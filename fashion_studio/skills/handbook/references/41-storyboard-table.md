# 分镜表人机协同

`dataTable` 是画布上的分镜记录，不是生成节点。人和主脑先对着表把剧情写清楚，再把某一行抄到已有的生成 / Look 节点。用户开火。

先读本分册再动表。操作 skill 仍是 `canvas_edit`。

## 工作流（必守）

禁止 `canvas_patch_node` 传 `rows` / `columns`。`get_node.vars.rows` 按列 id 存放，整表写回或用中文列名当 id 会清空未点名的格子。只改点名的格，或只追加新行。

1. 确认画布：走 `canvas_edit`。先 `canvas_current`。本会话还没有画布时，`none_mounted` 再 `query_canvases`。本会话已经在改画布 A 时，打开的仍是 A 或未挂载就继续 A；打开的是另一张且用户没点名，先问再写。然后 `canvas_get_graph`。用户 cite 了 `@ext:fashion_studio/node:{canvasId}:{nodeId}` 视为该表已确认。
2. 扫表：图摘要 `include=table`（列 + 前 3 行预览）。**全表必须 `table_get`**。不要把 `get_node.vars.rows` 当写回模板。
3. 共写：按下表选工具。改完用一句话说明改了哪几格 / 加了几行，必要时再 `table_get` 核对。
4. 对表：镜号、时长、机位、提示词、参考齐了，先问用户「这张分镜表可以定了吗」。未确认不要往生成节点抄。
5. 抽出：确认后另建或改 `aiGenerate` / `aiVideoGenerate` / `batchLook` / `batchMultiLook`，把该行字段写进去。Look 确认引擎后只挂一台。
6. 人类明确要求生成走 skill `generate_run`。表不接线。禁止 `dataTable` → 引擎。

## 工具（读 / 改格 / 增行 / 删行 / 改列）

| 原子 | 工具 | 写法 | 不要 |
|------|------|------|------|
| 扫列 / 行数 | `canvas_get_graph` `include=table` | 看 `columns`、`rowCount`、`nonempty`、`preview[].prompt` | 把预览当全表 |
| 读表 | `table_get` | 单元格按**列名**返回。`offset`/`limit`/`columns` 切片 | 把结果整表写回；用 `get_node.vars.rows` 当底稿 |
| 改格（单格 / 批量 / 跨行跨列） | `table_set_cells` | `cells=[{row,col,value,mode}]`。`row`=下标或行 id；`col`=列名或 id（`提示词`/`参考素材`/`镜号`/`时长秒`/`机位`）。`mode=set\|append\|remove\|clear` | `canvas_patch_node` 传 `rows`/`columns`；为改一格重写整行 |
| 追加 / 插入行 | `table_insert_rows` | `at=append`（默认，先填表尾空行）或插入下标。`rows=[{列名:值}]`，可只写部分列。22 镜一次 insert | 用 patch 重写 `rows`；`table_import` 继续编辑 |
| 删行 | `table_delete_rows` | `rows`=下标或行 id 数组 | 为删一行重写整表 |
| 增 / 删 / 改列 | `table_edit_columns` | `op=add\|remove\|update`。`add` 要 `name`+`type`；`remove`/`update` 用 `col`=列名或 id | 改名时换 id；整表替换 `columns` |
| 改表名 | `canvas_patch_node` | `{"label": "第二场分镜"}` | 顺带传 `rows` |
| 整表换入 | `table_import` | 已有 xlsx。**会覆盖已有行** | 继续编辑；用 patch 塞整份 `rows` |
| 整表导出 | `table_export` | 可选 `file_path` | 在聊天里贴 50 行 |
| 挂参考 | `query_assets` / `insert_asset` → `table_set_cells` | 素材列写**库里的数字 id**（数组或 `"8,12"`）。已有参考用 `mode=append` | 写 `图1` / 文件名 / 路径；`mediaInput` → 表；`mode=set` 覆盖已有 id |
| 删一格参考 | `table_set_cells` | `mode=remove` + 要删的 id；或 `mode=clear` 清空该格 | 清掉整行 |
| 抽出到生成 | `canvas_patch_node`（目标节点） | 见下一节 | 从表往引擎 `connect` |

默认列：**镜号** `shot`、**时长秒** `dur`、**机位** `camera`、**提示词** `prompt`、**参考素材** `refs`。读写优先用列名。导入按列名对齐类型。

## 续写口令（22 镜不会丢已写内容）

1. `table_get` 看 `rowCount` / `nonempty` / 已有行。
2. **已有行改格子**：`table_set_cells`，只列要改的 `{row,col,value}`。未列出的格原样保留。
3. **再加新镜**：`table_insert_rows`。不要按「我重新生成 22 行」去 patch 整表。
4. **补参考**：先 `query_assets` 拿到 id，再 `mode=append`。`mode=set` 会替换该格整份 id 列表。
5. 一次 `cells` 最多 200 格；跨行跨列就是把那些格子都列进去。

```json
{"cells":[
  {"row":0,"col":"提示词","value":"特写推镜"},
  {"row":0,"col":"参考素材","value":[8],"mode":"append"},
  {"row":3,"col":"时长秒","value":4}
]}
```

```json
{"at":"append","rows":[
  {"镜号":1,"提示词":"开场"},
  {"镜号":2,"提示词":"过肩"}
]}
```

## 素材列规则

- 单元格只存素材库 **数字 id**，不要写 `图1` / `视频1` / 文件名。
- token（`图1`/`视频1`/`音频1`）只出现在**该行提示词**里，按这一行 `asset[]` 的 kind 从 1 编号。
- 先 `get_asset` / `query_assets` 确认 id 存在。不存在的 id 会被拒绝，表不改。
- `append` 去重追加；`remove` 只删列出的 id；`set` 替换该格。

## 按列名读一行（抽出时用）

不要依赖已删除的 `bindings`。按下表找列（name 或 id 命中即可）：

| 字段 | 列名 |
|------|------|
| prompt | 提示词 / prompt |
| duration | 时长秒 / 时长 / duration / dur |
| shot | 镜号 / shot |
| camera | 机位 / camera |
| refAssetIds | 任意 `type=asset[]` 列，按列顺序拼 id |

该行提示词里的素材 token 按**这一行** `asset[]` 的 kind 从 1 编号。不要读表节点的 `incomingMedia`（表没有）。

## 抽出到生成 / Look

用户确认整表之后，才抄一行。一次抄一个目标节点。

| 目标 | 写什么 | token 口径 |
|------|--------|------------|
| `aiGenerate` / `aiVideoGenerate` | `prompt`（视频可加 `duration`）；参考用 `mediaInput` + `connect` 或该引擎自己的参考栏 | 目标节点 `incomingMedia[].token` |
| `batchLook` | `looks[i]` + 共用 `refAssetIds`。图像才可写 `systemPrompt`；视频不要写 | Look 栏位自己的参考，不是表的 token |
| `batchMultiLook` | `looks[i]` + 对齐的 `lookRefAssetIds`。同上，视频禁写共用约束 | 同上 |

抄过去后，表里的 `图1` 必须按**目标节点**的 incoming 重新编号。不要原样粘贴表内 token，除非两侧参考顺序碰巧一致。

## 禁止

- `canvas_patch_node` / `canvas_update_node` / `canvas_save_flow` 传 `rows` 或 `columns`
- 把 `table_get` / `get_node` 的整份行数组当下一轮写回底稿
- `table_import` 做继续编辑（它整表替换）
- `startJob` / 代点生成
- `dataTable` → 任何生成引擎
- `mediaInput` → `dataTable`
- 列绑定、`bindings.*`、`runLimit`、`selectedRowIds`
- 一行自动展开成一串节点
- 未确认表就往引擎灌提示词
- 素材列写 `图1` / 文件名 / 空数组覆盖已有参考

## 和用户怎么说话

- 先复述表：有几行有内容、缺哪一列、哪一行提示词空着。
- 改格时引用镜号或行号：「第 3 行提示词改成…」。
- 参考用素材 id，并说明该行会变成 `图1`/`视频1`。
- 定表后再问：这一场用哪台已点名的引擎，还是进 Look 批量。
- 用户右键表节点「发送主脑」= 该表已确认，直接 `table_get`，不要再问「是哪张表」。
