# 分镜模式（storyboard）· 配方与上线状态

> **状态（v0.22.0）**：**未上线**。本文是设计与操作约定；对应工具只有出现在你的工具列表里才可用。
> 如果用户要「实拍照片 → 逐镜参考图生成」，而工具列表里没有 `talk_studio__analyze_materials` 等工具 → 明确说「分镜模式还在开发（v0.23+）」，给出口播模式的替代路径，**禁止编造调用**。

## 目标链路（对齐 Eli 视频里的 8 步）

```
实拍照片(多张) + 声音样本
  → ① 素材视觉分析（素材卡）
  → ② 分镜脚本（场景结构 + 逐秒镜头 + 参考图绑定 + 发声窗口 + 台词）
  → ③ 按镜配音（克隆音色，每镜独立 wav）
  → ④ 逐镜参考生视频（Seedance 2.0 / HappyWan 多参考图引擎）
  → ⑤ 拼接 + 字幕 + BGM 精剪 → 质检 → 交付
```

## 规划中的工具与调用顺序（上线后照此执行）

| 步 | 工具 | 关键参数 | 产物 |
|---|---|---|---|
| 0 | `create_project(title, mode="storyboard")` | 新建时选模式 | project.mode |
| 1 | `add_material(id, file)` × N（+ `dedupe` 去重/自动读尺寸） | uploads 文件名 | materials（带 role / analysis_json） |
| 2 | `analyze_materials(id, material_ids?, force?)` | 逐图 → material_card JSON | 每张图的 caption / 卖点 / 主体 / OCR / usable_as |
| 3 | `gen_script(id, duration=15, extra="")` | 素材卡 + 时长 + 比例 + 引擎单镜上限 → script_json | script_json + shots 行 |
| 4 | `update_script(id, shot_idx?, patch=… / script_json=…)` | 改单镜台词 / 换参考图 / 调时长 | 重新校验 |
| 5 | `gen_script_tts(id, shot_idx?="", voice_id?, tone?)` | 按镜配音 | shots.audio_file / dur |
| 6 | `estimate_cost(id, engine, resolution)` → 确认门 → `gen_shot_video(id, shot_idx?="", engine?, aspect?, resolution?, with_audio?, confirm=true)` | 逐镜提交 | shots.task_id / state |
| 7 | `shot_status(id, shot_idx?)` | 查进度；全完成自动拼接 + 逐镜字幕 | storyboard 成片版本 |
| 8 | `assemble_storyboard(id, label?, bgm?, set_final?)` | 重拼 / 精剪（可接 Remotion） | storyboard 成片 |
| 质检 | `qa_report(id)` | 同口播 | qa_json |

## 引擎选择（规划）

- `happywan`：参考图（人物）+ 音频切片 + 导演稿提示词，**每镜 ≤10 秒**，约 0.8 元/秒，已有实现（v0.21 起用于口播分片）。
- `seedance`：RunningHub Seedance 2.0 VIP 参考生视频（多参考图）。节点需 `rh_app_nodes` 探明后再接；探测不通该引擎标「未就绪」。

## 分镜脚本的硬规则（LLM 侧由 llm_skills/script_director 执行；Agent 侧只做核对）

1. Σ 镜头时长 = 目标时长；每镜时长 ≤ 引擎单镜上限。
2. 每个镜头的 `ref_materials` 只能引用素材卡里存在的 id（如 `img:3`）。
3. 每镜必须有：景别/角度、画面与动作、信息任务（[B0x] 证据编号）、场景/光线、说话人/发声方式、发声窗口、台词原文。
4. 台词字数 ≤ 发声窗口时长 × 4.5（中文口播约 4.2 字/秒）。
5. 参考图/音色没有的，不编造。

## 与口播模式的差别（一句话）

| | 口播模式 | 分镜模式 |
|---|---|---|
| 输入 | 一篇文案 + 1 张人物图 | 一堆实拍图 + 声音样本 |
| 文案来源 | 改写 / 提取 / 人写 | LLM 看图写分镜脚本 |
| 视频生成 | 整段音频 → 数字人（1 张图） | 逐镜 → 参考生视频（每镜多张参考图） |
| 最小单元 | 项目 | 镜头（shots） |
| 返工粒度 | 整片 | 单镜 |
