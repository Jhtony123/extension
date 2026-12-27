# 自定义生成节点

这里说的是**新节点种类**（JSON spec），不是往画布拖一个内置 `aiGenerate`。定义落在 `data/extensions/fashion_studio/custom_node/`，插件升级不覆盖。

操作 skill：`custom_node`。画布落地：`canvas_edit`。配模型：`model_config`。

## 何时用

- 「新增一种节点」「品牌调性工具箱」
- 「给这个 HTTP 模型做个生图/生视频/TTS 节点」

不要用：只是在当前画布加 RH/Comfy 或其它内置节点 → 直接 `canvas_add_node`。本机 Comfy 工作流不要做成 `backend=comfyui` 种类，用 `comfyui` 节点 + `marketAppId`。

## 选型

| kind | 用途 | 画布外观 |
|------|------|----------|
| `toolbox`（默认） | 产提示词 | 工具箱 |
| `note` | 文本备注 | 便签类 |
| `media` | 素材进出 | 媒体壳 |
| `generate` | 真的出图/视频/TTS | 按 `generate.media` 对齐预置节点 |

`generate.backend`：

| backend | 何时 | 注意 |
|---------|------|------|
| `model_bus` | 模型总线上已有的一行 | 节点内模型下拉；`allow_model_ids` 可收窄 |
| `http_json` | 新厂商 HTTPS JSON | `allowed_hosts` 必填；仅 https |
| `comfyui` | 不要用本种类 | 画布 add `comfyui`，`list_workflows` 后 patch `marketAppId` |

`generate.media`：`image` | `video` | `tts`（音频只做 TTS，不做 ASR）。

## 工具顺序

1. `fashion_studio__custom_node_schema` — 看字段与 `scaffolds`。
2. `fashion_studio__custom_node_list` — 勿占用已有 type。
2b. `fashion_studio__custom_node_validate` — 不落盘预检 spec。
3. 从 schema.`scaffolds` 复制脚手架后改自己的 `type`（小写开头 `[a-z0-9_]`，不可与 `aiGenerate` 等内置重名）。脚手架 **不会** 自动出现在 `custom_node_list`：
   - `custom_image_generate` → 对齐 `aiGenerate`
   - `custom_video_generate` → 对齐 `aiVideoGenerate`
   - `custom_tts_generate` → 对齐 `aiTts`
4. `fashion_studio__custom_node_upsert`（优先整份 `spec_json`）。
5. 生成节点再 `list_models` / `upsert_model` / `set_model_secret`。未知厂商：`adapter=http_json` + `endpoint` + `secret_slot`。
6. `canvas_add_node(type=<自定义 type>)`。字段在 `fieldValues`，用 `canvas_get_node` / `canvas_patch_node` 按 field.id 写。
7. 参考图：有 `media_in` 则 `mediaInput`+`connect`。禁止为参考图走 `media_input_for_ref` 旁路。`kind=generate` 且 backend 为 http_json / model_bus：人类授权后 `canvas_run_generate`。禁止 `start_job`，不要点页面生成。

`fields` 在 generate 节点里是 **extra API 参数**，不要用它们覆盖用户 prompt。`prompt_template` 的 `{field_id}` 给工具箱用；HTTP 生成一般不需要。

## http_json 变量

`{{prompt}}` `{{model}}` `{{secret}}` `{{endpoint}}` `{{inference_base}}` `{{dashscope_base}}` `{{field.<id>}}`。密钥只来自所选模型的 `secret_slot`。host ∈ `allowed_hosts` ∪ 插件 `allowed_domains`。

## 案例

### A. 品牌调性工具箱

- `kind=toolbox`，`fields=[{id:mood,…}]`，`prompt_template="{mood}, fashion editorial"`
- 画布上 add 该 type，patch `mood`，`kind=prompt` 连到 `aiGenerate`

### B. 第三方 HTTPS 生图

- 从 `custom_image_generate` 复制，改 `type`/`url`/`allowed_hosts`/`json_path`
- upsert 模型行 `adapter=http_json`
- add 节点 → 挂参考 → 授权后 `canvas_run_generate`。不要点页面生成

### C. 绑定已有百炼型号

- `backend=model_bus` `media=image`，`allow_model_ids=["bailian_qwen_image_3_pro"]`
- 不要改内置 `aiGenerate` 源码

## 禁止（与 skill `custom_node` 一致）

`start_job` · `rewrite_flow_json` · `media_input_for_ref` · `public_comfy_url` · `page_assist_click_generate` · `market_write`

**准备 ≠ 开火。** `run_authority=user_only` 只禁 Run，不禁 upsert 定义、不禁 patch 已有 `marketAppId`。不要把 workflow 整表写入实例 `data`。不要写 `ui-src`。
