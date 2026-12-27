# Desktop Agent Extensions

个人 Desktop Agent 用户插件集合。每个插件一个独立目录，可直接复制到 `DesktopAgent/extensions/user/` 下使用。

## 插件列表

| 目录 | 名称 | 说明 |
|------|------|------|
| [visual_library](visual_library/) | 视觉素材图鉴 | AI-native 视频创作视觉素材库：三库（风格库·图片画风 / 动效库·HTML 动效 / 白模库·动作骨架）+ 视频类型配方卡 + 带货视频成片/对标卡维度；分页浏览、混搭裂变、卡片内嵌播放、关联文件入库（单文件/多选/文件夹，复制进插件存储）、reveal_file（资源管理器定位）。人与 AI 共用同一 SQLite 库，全部增删改查均有对应 MCP 工具。 |
| [fashion_studio](fashion_studio/) | 印象画布 | 本地素材库 + 无限画布（v0.4.49）：素材入库/分组/打标、画布节点（图片 / 视频 / 音频 / RunningHub 标准模型 / ComfyUI / 自定义节点）、提示词模板、历史记录；86 个 MCP 工具 + 11 篇 Agent 技能（handbook 主说明书 + references 分册）。前端为打包好的 React 产物（`ui/assets`）。 |
| [talk_studio](talk_studio/) | 口播工作台 | 口播数字人一站式工作台：多项目 → 文案改写 → 克隆音色配音 → 数字人口播视频（RunningHub 云 / 本地 ComfyUI 双引擎）→ 配图 → 内置时间轴自动剪辑（字幕/BGM/空镜）→ 质检报告 → 剪映导出；全部能力均有 MCP 工具，AI 与人共用同一 SQLite 库。v0.22.0 起技能分两套：`skills/`（Agent 操作：workbench_ops / page_assist）+ `llm_skills/`（插件内 LLM 提示词：rewrite / humanize / titles / video_prompt / illustrate）。 |

## 使用方式

1. 将插件目录复制到 Desktop Agent 的 `extensions/user/` 下；
2. 重启或热加载插件（管理页「插件」列表中可见）；
3. 会话输入 `/ext:<插件名>` 激活工具（如 `/ext:visual_library`）。

数据（SQLite 库、上传媒体）保存在 Desktop Agent 的 `data/extensions/<插件名>/`，不在本仓库内；仓库只存代码与说明书。
