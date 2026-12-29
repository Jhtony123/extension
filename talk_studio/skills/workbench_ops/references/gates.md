# 确认门 · 异步轮询 · 失败恢复

## 1. 计费确认门（硬门）

调用任何**会扣钱 / 花长时间**的工具前，先用一句话报清「做什么、多少钱、多久」，等用户确认。

| 工具 | 计费 | 报价话术模板 |
|---|---|---|
| `gen_video(engine="happywan")`（**默认**） | 480p ≈0.38 元/秒（720p ≈0.75） | 「HappyWan 参考生视频 480p，约 X 秒 ≈ Y 元，按停顿分 N 段（每段 ≤30 秒），确认提交吗？」 |
| `gen_video(engine="runninghub")` | 约 0.055 元/秒 | 「数字人视频走 RunningHub，约 X 秒 ≈ Y 元，约 N 分钟，确认提交吗？」 |
| `gen_video(engine="local_comfyui")` | 0 元 | 「走本地 ComfyUI，不花钱，但约 13 分钟/段、串行 N 段，确认现在开始吗？」 |
| `illustrate(provider="runninghub")` | 计费（张数） | 「配图走 RunningHub，X 张，确认吗？」 |
| `illustrate(provider="comfyui")` | 0 元 | 本地，可直接跑（ComfyUI 没开要提示） |
| `tts` / `enroll_voice` / `voice_preview` | 百炼计费（很小） | 一般不用单独确认；但一次要合成很长文案时提一句 |
| `remotion_edit` | 0 元（本地渲染，耗时） | 告知「大约 3~5 分钟」即可 |

**不要**为了报价去调用付费工具；费用用 `audio_duration`（`get_project` 里有）或文案字数估算：时长 ≈ 字数 ÷ 4.2。

## 2. 异步轮询纪律

- `gen_video` 提交后返回 `task_id`、`chunks`；此时 `video_status="running"`。
- 提交后**最多调一次** `video_status(id)` 看是不是已经好了（本地引擎可能很快）。
- 还是 `running` → 告诉用户：已提交、第几段、预计还要多久（RunningHub 约 8 分钟/段、HappyWan 3~5 分钟/段、本地约 13 分钟/段），并说「好了我再查 / 你回来说一声」。
- 用户回来说「好了吗」→ 再 `video_status(id)`。**不要**在同一个回合里连续轮询多次。
- `video_status` 返回 `done` 时会自动拼接成片并登记版本；接着走下一步（字幕/精剪）即可。

## 3. 失败恢复

| 现象 | 处理 |
|---|---|
| `ok=false`，`error.message` 里有「未配置 … Key」 | 告知用户去 Desktop 设置 → 模型与 API Key / AIGC 平台 配置；不要重试 |
| 「还没有配音，不能生成视频」 | 回上一步 `tts(id)` |
| 「还没有数字人形象」 | `add_avatar(image_file=…)`（先确认图在 uploads）→ `update_project(avatar_id=…)` |
| 「配音文件丢失 / 形象图片丢失」 | uploads / downloads 里的文件被清理了；让用户重新上传，或重跑 tts |
| `gen_video` 提交报 RunningHub 错误（余额/额度/参数） | 原文转给用户；换 `engine="local_comfyui"`（0 元）是否可行由用户决定，**不要自动重复提交同一付费任务** |
| `video_status` 返回 `failed` | 读 `video_status` 的 summary / `list_tasks(project_id=id)` 里的 message；给出原因 + 建议（重试 / 换引擎 / 缩短时长） |
| 视频生成中途改了文案 | 下游已清空，从 `tts` 起重做；提醒用户 |
| 拼接失败 / 渲染失败 | 把错误原文贴给用户；`list_tasks` 看哪一步失败；本地渲染类失败可建议重试一次 |
| 工具返回「not_found」 | `list_projects` 重新确认项目 id，不要换着 id 乱试 |

## 4. 改稿与重跑的代价（先告诉用户）

- `update_project(copy_text=…)` / `rewrite_copy` / `humanize_copy` → 配音、视频、成片**全部失效**。
- 只改标题/话题/`video_prompt_extra` → 不影响已有配音与成片。
- 重跑 `tts` 会生成新 audio 文件；重跑 `gen_video` 会重新扣费。
- `gen_subtitle` / `remotion_edit` / `auto_edit` 重跑会覆盖同名产物，不会重复登记一堆版本。
