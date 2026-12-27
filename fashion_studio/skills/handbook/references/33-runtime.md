# 底层运行时：日志、任务历史、召回

画布插件有两套入口。主脑只用 MCP（搭图 + **明确授权后**提交生成、取消、召回或本地跑）。生成/召回是 **Job**。**明确授权才开火**：人类说「帮我生成图片/视频/音频」才 `canvas_run_generate` / `canvas_look_run`。停走 `canvas_cancel`。召回走 `canvas_recall`。本地缩放/出线稿/录白模走 `canvas_run_node`。不要点 `fs-gen-run` / `fs-gen-stop` / 历史页召回。图像标注二次改图用 MCP `canvas_annotate_redraw`。

## 两套入口

| 层 | 谁调 | 例子 | 主脑 |
|----|------|------|------|
| **MCP**（`fashion_studio__*`） | 会话 ToolGroup | `query_tasks` / `query_assets` / `canvas_get_node` / `canvas_run_generate` / `canvas_look_run` / `canvas_annotate_redraw` | 可读可编排（仍守确认点与生成授权门；标注链路默认可提交） |
| **Job**（`run.py`） | 画布 UI 或 MCP 提交 | `ai` 生图、`video_generate`、`tts_generate`、`rh_submit`、`comfy_generate`、`recall_generation_task` | 生成 / 取消 / 召回走 MCP；**禁止**点页面按钮。两边交进核的键由 `tests/fixtures/fashion_studio/job_params/` 金样锁。取消后果对照 `tests/fixtures/fashion_studio/cancel_observe/checklist.json`（Look「取消剩余」只停 `running`/`loading` 子节点；观察窗保持 UI 分叉） |

`get_task_result` 与 `recall_generation_task` 是同一 Job 处理器。主脑走 `fashion_studio__canvas_recall`（授权后）。人类仍可在 `#/history` 点「召回」。

## 数据落点（只读认知，勿手改库文件）

| 路径 | 内容 |
|------|------|
| `data/extensions/fashion_studio/plugin.db` | 素材 / 画布 / `ext_fs_tasks` / RH 超市 |
| `data/extensions/fashion_studio/custom_node/` | 用户自定义节点 JSON |
| `data/extensions/fashion_studio/models.json` | 用户模型 overlay |
| `data/logs/system/sidecar.log` | 宿主 + 插件 Job 的 JSON 系统日志 |
| `data/logs/system/workflow.log` | 会话工具/对话可读轨迹 |

查库用 MCP。查日志用 L0 `query_logs`。不要 `Read` 上述大文件，不要跑 `scripts/grep_logs.py`（一次性调试脚本）。

## 日志查询（L0 `query_logs`）

常驻，不依赖本插件 ToolGroup。卡死场景先 `harness_inspect`，不要用本工具当任务状态机。

| 参数 | 画布排查怎么填 |
|------|----------------|
| `scope` | `system`：sidecar + workflow；只要对话/工具轨迹用 `workflow` |
| `filter` | 必填。空串=最近行。画布用 `fashion_studio` / `ext_fs` / `qwen` / `wan` / `runninghub` / `comfy` / `canvas_id` / `local_job_id` |
| `limit` | 默认 50，先小后大 |
| `level` | 失败时 `ERROR` 或 `ERR` |
| `category` | 可选 `tool` / `api` / `model` |

### 用法

1. 用户说「生成失败 / 卡住 / 没回写」：先 `fashion_studio__query_tasks`（见下），再 `query_logs`。
2. `query_logs(scope="system", filter="fashion_studio", level="ERROR", limit=40)`。
3. 有 `local_job_id` / `external_task_id` / Comfy `prompt_id` 时，再用该 id 当 `filter` 收窄。
4. 要看主脑刚调了哪些 MCP：`scope="workflow"` + `filter="fashion_studio"`。
5. 摘要错误给用户（Key、超时、WorkspaceId、Comfy 连不上）。不要整段粘贴日志。

`scope=script` 是宿主脚本 runner，不是画布 Job。`scope=terminal` 是可见终端。

## 生成任务查询（MCP `fashion_studio__query_tasks`）

只读历史，**不代替生成，也不触发召回**。不含超市探测、模板 CRUD、phase4 本地工具。

```
fashion_studio__query_tasks(status?, module?, canvas_id?, job_id?, limit?, offset?, summary?)
```

| 参数 | 值 |
|------|-----|
| `status` | `running` / `done` / `failed` / `pending`；省略=全部 |
| `module` | 见下表。`ai_generate` 也含旧行 `edit`；`ai_video_generate` 含 `video` |
| `job_id` / `local_job_id` | 按提交返回的 id 查一行。`code=not_indexed` 表示历史未落库，先看 `canvas_get_node.runtime` |
| `canvas_id` | 只看这一张画布上的历史行 |
| `limit` | 默认 50，最大 200 |
| `offset` | 翻页，默认 0 |
| `summary` | `true` 或 `view=summary` 时省略 `prompt_used` / `params_json`；看完整提示词不要开 summary |

| module | 节点 / 引擎 |
|--------|-------------|
| `ai_generate`（旧 `edit`） | 内置图像节点 `aiGenerate`（少用） |
| `ai_video_generate`（旧 `video`） | 内置视频节点 `aiVideoGenerate`（少用） |
| `ai_tts`（旧 `tts`） | `aiTts` |
| `runninghub` | `runninghub` |
| `comfy_generate` | `comfyui` 或 custom `backend=comfyui`。瞬时失败（unreachable / prompt rejected / failed / no output / upload failed）自动重试 2 次；`cancelled` / `timeout` / `spec_invalid` 不重试 |
| `custom_generate` | 自定义 HTTP / model_bus |

返回列：`id`（历史行，召回用这个）`module` `prompt_used` `params_json` `model_name` `status` `error_message` `duration_ms` `provider` `external_task_id` `local_job_id` `canvas_id` `canvas_node_id` `webapp_id` `input_asset_ids` `output_asset_ids` `created_at`。

已成功产物另可 `fashion_studio__query_assets(source=ai_generated)`，读 `ai_metadata.generation`（`prompt` / `lookIndex` / `nodeType`）。

### 主脑怎么用一行任务

1. **禁止臆造** `fashion_studio__insert_task`（那是系统落库，不是补历史）。
2. **禁止**未点名就 `clear_generation_tasks`（只清历史行，不删素材）。
3. `status=done` 且 `output_asset_ids` 非空：`get_asset` 各 id；`source_missing` 则当文件丢了（见召回）。否则按 `31-assets.md` 挂回画布。
4. 复述时写清：类型、状态、`prompt_used` 摘要、`canvas_id`/`canvas_node_id`、外部 id、产出 asset id。不要整表 `params_json`。

这些 Job id **不在** NVC `vars` 里，而在 `canvas_get_node` 的只读 `runtime`（`historyTaskId` / `jobId` / `lastJobId` / `comfyPromptId` / `remoteTaskId` / `taskId`）。对照历史也可用 `query_tasks` 的 `local_job_id` / `external_task_id` / `canvas_node_id`。不要拿去开 Job。

## 召回（授权后 `canvas_recall`）

Job：`recall_generation_task`（别名 `get_task_result`）。入参本地 `ext_fs_tasks.id`（或 `external_task_id` / `local_job_id` / `canvas_node_id`）。节点右键召回成功则入库并回写该节点 `resultUrl`。历史页「召回」传 `skip_canvas=true`：可重复点击，成功只入库并进入素材库，不回写画布节点。按节点召回用 `canvas_id` + `node_id`（不要把画布 id 塞进 `task_id`）；只拿历史行时才传 `task_id`。失败行的 `error_message` 是接口返回原因，历史表「错误返回原因」列直接展示。

### 主脑流程

| 查到的状态 | 主脑做 | 对用户说 |
|------------|--------|----------|
| `done` + 产出文件在 | `get_asset` → 挂节点 / 说明已在库 | 不必召回 |
| `done` 但 `source_missing` 或产出空 | 人类要求召回则 `canvas_recall` | 已提交召回 Job，用 `query_tasks` 等到终态 |
| `running` / `failed`，且有 `external_task_id` 或 `local_job_id` | 解释原因；人要停则 `canvas_cancel`，要找回则 `canvas_recall` | 远端仍跑会提示稍后再召回 |
| 无外部 id 也无 `local_job_id` | `not_recallable` | 旧行只能浏览；要结果需重新授权生成 |
| 节点已删、召回后只会入库 | — | 「结果进素材库，请从库挂到画布」 |

### 后端怎么分支（解释用，勿自己调）

| 条件 | 后端 |
|------|------|
| `module=runninghub` 或 provider=RH | 查 RH `external_task_id`；SUCCESS 下载入库 |
| `comfy_generate` / Comfy provider | `recall_comfy_by_prompt_id` |
| 内置视频 / video module | 本地 Job 仍在跑或已有产物时只走本地。否则 `recall_video_by_remote_id` |
| 生图 / 语音且 `external_task_id` 属于 http_json 模型 | 本地 Job 仍在跑或已有产物时只走本地。本地过期或失败后才按任务号再查远端，不重新上传参考图。任务号在创建成功时写入历史，失败也保留 |
| 其它 | 查本地 extension `local_job_id`；过期则失败 |

重复召回且已 `done`、文件还在：再次返回已有结果，不重复下载。历史页每次成功都进入素材库，并按图片/视频/音频打开对应分类。没有 `external_task_id` 且本地 Job 已过期：无法再取回文件；若行上已有 `error_message`，保留原来的接口原因，不改写成过期说明。

关画布**不**取消进行中的 Job；历史里仍可能是 `running`，只能用户召回或等它自己结束。

## 排查顺序

1. `query_tasks`（`status`/`module` 收窄）→ 有无行、错误句、产出 id。节点侧用 `canvas_result` 拿 `heal_hints` / `preview_url` / `file_path`。
2. 有产出：`get_asset` 或直接读 `canvas_result.file_path`；要对齐 look 再 `query_assets(source=ai_generated)`。
3. 仍不明：`query_logs(scope=system, filter=fashion_studio, level=ERROR)`。
4. 像没 Key：`list_models` 看 `key_configured`（`32-models.md`）。
5. 可修 `heal_hints`（`empty_prompt` / `missing_reference` / `market_not_selected` / `upstream_blocked`）自动改一次再授权重提；修过一次仍失败则问人。
6. 要接回画布：已有 asset 走 `canvas_edit`；缺文件授权后 `canvas_recall`。生成授权走 `generate_run`，不要点按钮。镜头跟上用 `canvas_focus`。
