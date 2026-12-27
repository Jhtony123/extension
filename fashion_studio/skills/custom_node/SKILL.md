---
name: custom_node
description: >-
  为印象画布新增/修改/删除用户自定义节点类型（字段、提示词模板、端口、HTTP/模型总线生成脚手架）。用户说「新增一种节点」「做一个品牌调性工具箱」「给这个模型做个生图节点」时使用。
---

# 印象画布 — 自定义节点（custom_node）

## 何时使用

- 用户要**新的节点种类**（不是往已有画布上拖一个内置节点）。
- 已激活 `/ext:fashion_studio`。
- 定义落在 `data/extensions/fashion_studio/custom_node/`，插件升级不覆盖。

对外 skill 名：`ext_fashion_studio__custom_node`。

手册分册：`ext_fashion_studio__handbook` → `references/24-generate-custom.md`。本 skill 管 upsert 与脚手架。先 `custom_node_validate` 再 upsert。

## 工具

1. `fashion_studio__custom_node_schema` — 看字段约定与 `scaffolds`。
2. `fashion_studio__custom_node_list` — 已有自定义类型。
3. `fashion_studio__custom_node_upsert` — 创建或覆盖。优先传 `spec_json`（整份 JSON 字符串）。
4. `fashion_studio__custom_node_get` / `fashion_studio__custom_node_delete`。
5. 定义好后，用 `fashion_studio__canvas_add_node`（`type` = 自定义 type）放到画布上。
6. `fields` 会自动进入节点变量契约：主脑用 `canvas_get_node` / `canvas_patch_node` 按 field.id 读写（存在 `fieldValues`）。
7. 生成节点还要配模型：`fashion_studio__list_models` / `fashion_studio__upsert_model` / `fashion_studio__set_model_secret`。未知厂商用 `adapter=http_json` + `endpoint` + `secret_slot`。

## spec 要点

- `type`：小写字母开头，`[a-z0-9_]`，不可与内置类型重名（如 `aiGenerate`）。
- `kind`：`toolbox`（默认，Prompt 输出）/ `note` / `media`（素材进出）/ `generate`。
- `fields`：`id` / `label` / `type=text|textarea|select` / `options` / `prompt`。生成节点里 fields 是 **extra API 参数**，不要拿它们覆盖用户 prompt。
- `prompt_template`：用 `{field_id}` 拼提示词（工具箱用；HTTP 生成一般不需要）。

### kind=generate

| backend | 何时 | 画布外观 |
|---|---|---|
| `comfyui` | 本机 workflow | 现有 Comfy/RH 运行壳 |
| `model_bus` | 模型总线上已有的一行 | 对齐预置生图 / 生视频 / TTS |
| `http_json` | 新厂商 HTTP JSON | 同上 |

`generate.media`：`image` | `video` | `tts`（音频只做 TTS，不做 ASR）。

`http_json` 变量：`{{prompt}}` `{{model}}` `{{secret}}` `{{endpoint}}` `{{field.<id>}}`。仅 https；`allowed_hosts` 必填。密钥只来自所选模型的 `secret_slot`。

三条脚手架只在 `custom_node_schema` 的 `scaffolds` 里（**不会**自动写成可添加节点）。复制后改自己的 type，不要用脚手架 id 当最终 type：

- `custom_image_generate` → 外观对齐 `aiGenerate`
- `custom_video_generate` → 外观对齐 `aiVideoGenerate`
- `custom_tts_generate` → 外观对齐 `aiTts`

节点内模型下拉：同 `media` 且 `runtime=bound`；可用 `allow_model_ids` 收窄。

## 治理元数据（检索注解，不是 Policy 引擎）

| 字段 | 值 |
|------|-----|
| `id` | `ext_fashion_studio__custom_node` |
| `capability` | `fashion_studio.node_author` |
| `run_authority` | `user_only`（**只约束 Run**，不约束 Author upsert / patch） |
| `forbidden_actions` | `start_job`, `rewrite_flow_json`, `media_input_for_ref`, `public_comfy_url`, `page_assist_click_generate`, `market_write` |
| `admission` | `deterministic_schema_gate` |

**准备 ≠ 开火。** `run_authority=user_only` 禁止代点生成 / 禁止 `start_job`，**不**禁止本 skill upsert 定义、也不禁止 `canvas_edit` 写已有 `marketAppId`。不要把 workflow 整表写入实例 `data`；不要为参考图加 `mediaInput`（`media_input_for_ref`）；不要写公网 Comfy 地址（`public_comfy_url`）；不要新增超市写入工具（`market_write`）。

## 规则

- 先 list/schema 再 upsert，不要臆造已占用的 `type`。
- 不要改内置节点源码（`aiGenerate` / `aiVideoGenerate` / `aiTts`），不要写 `ui-src`。
- 不要把 HTTP 生成节点做成 RunningHub 超市导入壳。
- 不要整表重写 `update_canvas.flow_json`（`rewrite_flow_json`）。
- 不要替用户跑 Job，不要点 `fs-gen-run`（`page_assist_click_generate`）。
