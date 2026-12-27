# 模型配置手册

印象画布的生图 / 生视频 / TTS / ASR 模型与 API Key 在**插件模型总线**，不在宿主设置中心 / 自定义模型页。

操作 skill：`model_config`。配好后再按 `22` / `23` 建节点。

## 何时用

- 「配 RunningHub / Comfy / TTS Key」
- 节点下拉是空的、生成报未配置 Key
- 本机 Comfy 换端口；新厂商 HTTP 端点

## 预置行（不可删，可改字段）

| id | media | adapter | 型号 |
|----|-------|---------|------|
| `bailian_qwen_image_3_pro` | image | `http_json` | qwen-image-3.0-pro |
| `bailian_wan3_video` | video | `http_json` | wan3.0-video |
| `runninghub` | image | `runninghub` | RH 应用 |
| `qwen_audio_tts_plus` | tts | `http_json` | qwen-audio-3.1-tts-flash |
| `paraformer_realtime_v2` | asr | `dashscope_asr` | qwen-audio-3.1-asr-flash-streaming |

插件设置里的业务空间 ID 会把图像、视频、语音发到 `{WorkspaceId}.{region}.maas`（模板变量 `{{inference_base}}`）。Token Plan Key（`sk-sp-`）仍走 token-plan 域名。视频行缺 WorkspaceId 时无法提交。Comfy 用户行：`adapter=comfyui`，`extras.base_url` 如 `http://127.0.0.1:8188`。

工具顺序与写 Key 以 skill `model_config` 为准。`set_default_model` 的 id 必须 `runtime=bound`。

## 画布「添加…」模型对接

图像 / 视频 / 音频节点的模型下拉里有「添加…」。用户粘贴接口文档后，消息带 `【模型对接】`（芯片「模型对接」）。先读同一段里的 `媒体：image|video|tts` 和 `@ext:fashion_studio/node:{canvasId}:{nodeId}`。

立刻 `upsert_model`，不要提交生成，不要新建自定义节点种类：

- `media` 用消息里的 image / video / tts
- 一律 `adapter=http_json`。写清 `endpoint`、`extras.auth`、`extras.request.body_template`；异步再写 `extras.task`。百炼 `secret_slot=dashscope`，其它供应商用新的小写槽名
- 预置千问 `bailian_qwen_image_3_pro`、万相 `bailian_wan3_video`、语音 `qwen_audio_tts_plus` 改同一 id，并带上完整 `extras.request`。这三行不能 `remove_model`，也不要清掉仍在用的 `dashscope` 密钥
- `extras.display_name` 用用户写的显示名或文档标题
- `extras.ui_fields`：`id`、`label`、`type`（text / number / select / boolean / image）。有枚举就用 `select`。`options` 是字符串，或 `{"label":"显示名","value":"提交值"}`（`value` 可以是数字）。`default` 写 `value`，不要写整个选项对象。图像、视频、音频节点把这些字段画进和预置模型同一条工具条：胶囊上只显示短名，完整说明在点开的菜单里
- 参考图、服饰图、模特图、首帧写成 `type=image`，一槽一张
- 同一类图可多张时写 `extras.inputs`（`type=image_url[]`，`max` 按文档）。每种输入一个带标签的「+」。Look 扇出沿用这条线的标签，并复制模板上其它素材入线
- 可灵试衣：`product_image` 与 `person_image` 都是 `max=1`。`contents` 各一条，`url` 是字符串
- 告诉用户到插件【设置】填写该 `secret_slot` 的 API Key，再回到节点下拉切换
- 下线用户模型：`remove_model`。没有其它模型共用该槽时，一并清掉插件设置里的 Key。不要清掉仍被百炼或 RunningHub 使用的槽

`extras.auth` 为 `type=bearer` 时，请求头是 `Authorization: Bearer` 加密钥。`body_template` 里参考素材写成 `{{字段id}}` 或 `{{字段id_url}}`。开关和文本按字段 id 覆盖 body 里的同名键。异步任务的 `extras.task` 要有 `create.task_id_path`，以及 GET 查询的 `url`、`task_id_param`、`status_path`、`statuses.success`、`output_url_path`。

## 案例

### A. 用户贴了百炼 Key

- `set_model_secret({ "secret_slot": "dashscope", "value": "<用户原文>" })`
- `list_models` 确认目标行 `key_configured`
- 内置视频行若缺 WorkspaceId：`upsert_model` 补 `extras.workspace_id`

### B. 加 qwen-image-plus 用户行

```json
{
  "id": "user_qwen_plus",
  "media": "image",
  "adapter": "http_json",
  "model": "qwen-image-plus",
  "endpoint": "{{inference_base}}/services/aigc/multimodal-generation/generation",
  "secret_slot": "dashscope",
  "extras": {
    "auth": {"type": "bearer"},
    "request": {
      "body_template": {
        "model": "{{model}}",
        "input": {"messages": [{"role": "user", "content": [{"text": "{{prompt}}"}]}]}
      }
    },
    "response": {"json_path": "output.choices.0.message.content.0.image"}
  }
}
```

再 `set_default_model(media=image, id=user_qwen_plus)`（须 bound）。

### C. 本机 Comfy

```json
{
  "id": "user_local_comfy",
  "media": "image",
  "adapter": "comfyui",
  "model": "workflow",
  "extras": { "base_url": "http://127.0.0.1:8188" }
}
```

禁止公网 Comfy URL。

## 禁止

- `start_job` / 点生成
- 读宿主设置中心 Key（`read_settings_center_key`）
- 把画布模型配到 `model_catalog` 宿主页当唯一入口（画布有自己的总线）
