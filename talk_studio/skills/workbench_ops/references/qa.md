# 验收清单（交付前过一遍）

## 1. 一键质检

```
qa_report(id, output_id?)      # 不传 output_id 用最终成品
```
返回 `data.report`：

| 字段 | 看什么 | 处理 |
|---|---|---|
| `duration` | 成片时长（秒） | 跟 `audio_duration` 差 ≤0.3s 算正常 |
| `long_gaps` / `long_gap_count` | ≥0.45s 的长停顿列表 | 超过 3 处 → 建议 `auto_edit(tighten="on")` 收气口或重剪 |
| `loudness_lufs` | 响度（LUFS） | 明显偏低（如 < -20）→ 提示音量偏小 |
| `subtitle_cer` | 字幕回读错误率（whisper 回读 vs 字幕文本） | > 0.15 → 字幕跟配音对不上，重跑 `gen_subtitle` 或检查文案 |
| `long_subs` | 字数 > 14 的单行字幕 | 超过 2 条 → 建议 `gen_subtitle(max_chars="…")` 重分句 |
| `contact_sheet` | 抽帧拼图文件名（downloads 下） | 有异常帧（黑屏/花屏/错图）→ 回上一步换素材或重剪 |

## 2. 人工核对（Agent 自己看的）

1. `get_project(id).outputs`：确认最新版本 `is_final=true`，`final_url` 非空。
2. `list_outputs(id)`：有没有把旧版本误设成最终成品。
3. 成片版本 `label`：让用户一眼看出是「Remotion 精剪版 / 自动剪辑版 / 数字人原片」。
4. 字幕文本：`get_project` 里看 `subtitle_file`；错别字/品牌名是否与原稿一致（专名必核）。
5. 时长对账：`video_file` 的 probe 时长 ≈ `audio_duration`（`get_project` 里的字段）。

## 3. 交付

```
export_output(id, dest="<用户要的位置>", filename="<可读的文件名>.mp4")
share_deliverable(path="<上一步返回的完整路径>")
```
- 用户没指定位置就 `export_output(id)`（按设置 `export_dir`，空 = 桌面），再把路径发给用户。
- 交付时一句话说清：成片时长、画面比例、用了哪个引擎、哪一版是最终成品。
- 用户要自己剪：`export_to_jianying(id)` 导包；用户回传 mp4 后 `import_output(id, path=…)`。

## 4. 不该交付的情况

- `video_status` 还是 running / failed。
- `subtitle_cer` 很高或字幕明显没有出现（说明烧字幕没成功）。
- 最终成品指向旧版（用户改过台词却还在用旧片）。
