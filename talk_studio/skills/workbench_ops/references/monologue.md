# 口播模式 · 8 步操作配方

一条命令一句话就能推进：**照状态机走，缺哪步补哪步，不重复跑已经好的步骤。**

## 1) 建项目 / 定位项目

- 新建：`create_project(title="…", source_text="…", materials=["a.jpg","b.mp3"])` → 记下 `data.project.id`
- 已有：`list_projects()` → `get_project(id)` 确认现状（`status`、`video_status`、`audio_file`、`video_file`、`outputs`）

## 2) 原文案

| 来源 | 调用 |
|---|---|
| 用户贴的文案/想法 | `update_project(id, source_text="…")` |
| 抖音分享链接或分享文案 | `extract_copy(id, link="…")` |
| 已有本地音视频（在 uploads） | `add_material(id, file="x.mp4")` → `extract_copy_file(id, file="x.mp4")` |

## 3) 文案三连

```
rewrite_copy(id, style="hook", markers=1, extra="用户补充要求")
humanize_copy(id, extra="")
gen_titles(id, extra="")
```
- 没指定风格用 `natural`；要强开头 `hook`；要更短 `concise`。
- 也可以 `run_pipeline(id, steps="rewrite,humanize,titles")` 一次跑完（不加 tts 就停在文案）。
- 已有成稿只想润色：直接 `humanize_copy`。
- **注意**：任何文案改动都会让已有配音/成片失效（工具会自动清下游字段）——要告知用户「配音和成片需要重做」。

## 4) 音色

```
list_voices()                                   # 看有没有可用的
enroll_voice(name="博主", audio_file="voice.mp3", model="cosyvoice-v3.5-plus")
voice_preview(id="…")                           # 需要试听时
```
- `audio_file` 必须是 uploads 里的文件名（用户上传的参考音频）。
- 音色与模型绑定：cosyvoice 换型号要重新克隆；qwen 家族（qwen-audio-3.1/3.0）同 voice_id 可通用。
- 用户没指定就 `list_voices` 里挑 `is_default=1` 的。

## 5) 配音

```
tts(id, voice_id="…", tone="natural", speech_rate="", model="")   # 空=用项目/设置默认
```
- 返回 `audio_file` / `audio_duration`（秒）。记下时长，后面估费用用。
- 想先看提示词/口播稿对不对，可以只 `tts` 不动视频；不满意改文案重来。

## 6) 数字人视频（计费门）

```
gen_video_prompt(id, extra="多用手势、表情松弛")        # 可选：预览镜头提示词，免费
# —— 向用户报：引擎 / 时长 / 预估费用 / 预计耗时，等确认 ——
gen_video(id, engine="runninghub", prompt_extra="…")
video_status(id)                                       # 提交后查一次；running 就告知用户稍后再查
```
- 引擎选择：`happywan`（**默认**，480p ≈0.38 元/秒，按停顿 ≤30 秒分段，效果最好）；`runninghub` 0.055 元/秒；`local_comfyui` 0 元（约 13 分钟/段串行）。
- `engine` 留空用设置 `video_engine`——先用 `get_settings` 看看再报价。
- 视频需要的两件东西：**形象图**（`avatar_id`，没有就 `add_avatar` 后 `update_project(avatar_id=…)`）与**配音**（`audio_file`）。
- 全部片段完成后 `video_status` 会自动拼接并登记成片版本（kind=avatar）。

## 7) 字幕

```
gen_subtitle(id, max_chars="")        # 产出 subtitle_file(SRT) + subtitle_json
```
- 多数字幕由 `remotion_edit` / `auto_edit` 现场生成，**只有要单独烧字幕或导出剪映包时才必须先生成**。

## 8) 精剪成片（二选一，默认 Remotion）

```
remotion_edit(id, title_text="片头标题", ending_text="收尾大字", bgm="m:12", bgm_vol="0.18")
# 或
auto_edit(id, title_text="…", ending_text="…", bgm="m:12", tighten="on", fade="on")
```
- `remotion_edit` 为首选：逐句弹入字幕 + 标题滑入 + 收尾大字 + 配图叠化 + BGM 淡出 + 进度条；同步等待约「片长×3~6 倍」。
- `auto_edit` 是 ffmpeg 时间轴引擎，快，用于快速看效果。
- BGM 语义：传 `m:<素材id>`（`list_materials` 里音频素材）｜**省略 = 沿用项目 bgm_material_id**｜`""` 或 `none` = 明确不加。
- 想换字幕样式：传 `sub_size` `sub_color` `sub_y` `title_size` … 不传用设置默认。
- 配图空镜来自项目图片素材；需要补图先 `illustrate`。

## 9) 质检与交付

```
qa_report(id)                          # 长停顿 / LUFS / 字幕 CER / 抽帧拼图 qa_p{id}.jpg
export_output(id, dest="D:/Desktop/xxx.mp4")
```
- `export_output` 返回保存后的完整路径 → 再 `share_deliverable(path=…)` 给用户。
- 需要剪映自己剪：`export_to_jianying(id)` 只导包，不代剪；用户回传成片后 `import_output(id, path=…)`。
