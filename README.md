# Desktop Agent Extensions

个人 Desktop Agent 用户插件集合。每个插件一个独立目录，可直接复制到 `DesktopAgent/extensions/user/` 下使用。

## 插件列表

| 目录 | 名称 | 说明 |
|------|------|------|
| [visual_library](visual_library/) | 视觉素材图鉴 | AI-native 视频创作视觉素材库：三库（风格库·图片画风 / 动效库·HTML 动效 / 白模库·动作骨架）+ 视频类型配方卡 + 带货视频成片/对标卡维度；分页浏览、混搭裂变、卡片内嵌播放、关联文件入库（单文件/多选/文件夹，复制进插件存储）、reveal_file（资源管理器定位）。人与 AI 共用同一 SQLite 库，全部增删改查均有对应 MCP 工具。 |
| [fashion_studio](fashion_studio/) | 印象画布 | 本地素材库 + 无限画布（v0.4.49）：素材入库/分组/打标、画布节点（图片 / 视频 / 音频 / RunningHub 标准模型 / ComfyUI / 自定义节点）、提示词模板、历史记录；86 个 MCP 工具 + 11 篇 Agent 技能（handbook 主说明书 + references 分册）。前端为打包好的 React 产物（`ui/assets`）。 |
| [quanshi_finance](quanshi_finance/) | 泉市财务管理 | 鲜切牛肉火锅「供应链 + 多门店」财务经营驾驶舱：总览（年/月/日）· 采购（供应链总览 / 采购日录入 / 14 家供应商主数据）· 门店（多门店 / 门店日录入 / 日清对账 / 渠道穿透 / 三种 BEP）· 基础数据（门店信息 / 菜单 BOM / 部位图谱 / 整牛分割 / 经营参数 / 尽调对接）；集团参数与门店参数两层独立、集团模型=各店加总。纯静态管理页 + 40 个 MCP 工具，内置 75 天 mock 演示数据（`mock/quanshi_mock.sql` 可一键恢复）。 |
| [talk_studio](talk_studio/) | 口播工作台 | 口播数字人一站式工作台：多项目 → 文案改写 → 克隆音色配音 → 数字人口播视频（RunningHub 云 / 本地 ComfyUI 双引擎）→ 配图 → 内置时间轴自动剪辑（字幕/BGM/空镜）→ 质检报告 → 剪映导出；全部能力均有 MCP 工具，AI 与人共用同一 SQLite 库。v0.22.0 起技能分两套：`skills/`（Agent 操作：workbench_ops / page_assist）+ `llm_skills/`（插件内 LLM 提示词：rewrite / humanize / titles / video_prompt / illustrate）。 |

## 使用方式

1. 将插件目录复制到 Desktop Agent 的 `extensions/user/` 下；
2. 重启或热加载插件（管理页「插件」列表中可见）；
3. 会话输入 `/ext:<插件名>` 激活工具（如 `/ext:visual_library`）。

数据（SQLite 库、上传媒体）保存在 Desktop Agent 的 `data/extensions/<插件名>/`，不在本仓库内；仓库只存代码与说明书。

## 其他电脑部署

```powershell
# 1) 克隆到临时目录（仓库结构 = 每个插件一个子目录）
git clone https://github.com/Jhtony123/extension.git $env:TEMP\ext-sync

# 2) 复制插件目录到 Desktop Agent 的 extensions/user/（三个都可单独拷）
Copy-Item $env:TEMP\ext-sync\fashion_studio  <DesktopAgent目录>\extensions\user\fashion_studio  -Recurse -Force
Copy-Item $env:TEMP\ext-sync\talk_studio     <DesktopAgent目录>\extensions\user\talk_studio     -Recurse -Force
Copy-Item $env:TEMP\ext-sync\visual_library  <DesktopAgent目录>\extensions\user\visual_library  -Recurse -Force
Copy-Item $env:TEMP\ext-sync\quanshi_finance <DesktopAgent目录>\extensions\user\quanshi_finance -Recurse -Force

# 3) 日常更新
cd $env:TEMP\ext-sync; git pull
```

部署后还需要：

- **重启 Desktop Agent / 热加载插件**，管理页「插件」列表里能看到即可；会话里 `/ext:fashion_studio` 激活。
- **数据目录自动创建**：首次启用会在 `data/extensions/<插件名>/` 下生成 `plugin.db`（表结构来自插件内 `schema.sql`）与 `uploads/`；从旧机器迁移数据，把旧机的整个 `data/extensions/<插件名>/` 拷过去即可（`plugin.db` + `uploads/`，这两个不进仓库）。
- **密钥不入库**：`fashion_studio` / `talk_studio` 的百炼、RunningHub Key 在插件「设置」页填写（存本机密钥槽），或在系统环境变量里配 `DASHSCOPE_API_KEY` / `RUNNINGHUB_API_KEY`。
- **已打包的 UI**：`ui/assets/` 是构建产物，直接可用，不需要 `npm install`；要改前端源码需另找 ui-src 工程再构建。
- **`fashion_studio/scripts/`** 是一次性调试脚本（硬编码原机 `D:\DesktopAgent\data\extensions\fashion_studio\plugin.db` 路径），仅作参考留存，新机器上跑之前要改路径。
- 文档里出现的 `D:\DesktopAgent\...` 等绝对路径是原机器事实，新机器按实际安装路径替换。
