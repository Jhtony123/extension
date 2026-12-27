---
name: model_config
description: >-
  配置印象画布的生图 / 生视频 / TTS / ASR 模型与 API Key。用户说「配 RunningHub / Comfy / TTS Key」时使用。
---

# 印象画布 — 模型配置（model_config）

## 何时使用

- 用户要配置印象画布的生成模型、TTS、ASR、默认供应商或 API Key。
- 消息带 `【模型对接】`：按手册 `32-models.md` 的「画布添加模型对接」`upsert_model`，不要提交生成。
- 已激活 `/ext:fashion_studio`（或本 skill）。
- **不要**去设置中心 / 自定义模型页找生图、生视频、TTS、ASR。

对外 skill 名：`ext_fashion_studio__model_config`。

手册分册：`ext_fashion_studio__handbook` → `references/32-models.md`（预置行、WorkspaceId、Comfy `base_url`）。

## 工具

1. `fashion_studio__get_model_schema` — 先看 adapter 与必填字段。
2. `fashion_studio__list_models` — 已有行、默认、是否已配 Key（无明文）。
3. `fashion_studio__upsert_model` — 新增或改一行。优先 `spec_json`。
4. `fashion_studio__set_model_secret` — 写 / 清 Key。`secret_slot` 常用 `dashscope` / `runninghub`。
5. `fashion_studio__set_default_model` — `media=image|video|tts|asr` + `id`。
6. `fashion_studio__remove_model` — 下线用户模型。只能删用户行。下线会删掉这一行；若没有其它模型共用它的 `secret_slot`，设置中心里的 API Key 一并清除。百炼 `dashscope`、RunningHub 这类仍被预置模型使用的槽不要清。

## 写 Key

- **可以**写 Key，但必须是用户在本轮对话里给出的明文。
- 不要编造、不要从设置中心 / 环境变量猜测。
- 回显只有 `key_configured` / `key_hint`。不要把完整 Key 再读回给用户。

## 规则

- 未知 adapter 可以 upsert，但 `runtime=registered_unbound`，不能设为默认。
- 预置 id 可改字段，不可删。
- **准备 ≠ 开火。** 禁止 `start_job`、禁止点生成按钮。
