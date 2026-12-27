---
name: library_assist
description: 视觉素材图鉴使用说明书：教 Agent 如何用素材卡工具做视频创作（收录/检索/混搭裂变/存档），以及如何解读管理页点选元素与「发送给AI参考」芯片。
---

# 视觉素材图鉴 · Agent 使用说明

个人视频创作视觉参考库，分三库（对应原视频方法论）：
- **风格库**（图片形式）：定义 AIGC 画风——风格/运镜/光照/配色/构图/字体卡 + 34 张 beautiful_html_templates 模板视觉参考（`模板·` 前缀，可配合 frontend_slides 出片）。
- **动效库**（HTML 形式）：146 张 OpenMotion 官方模板卡，`preview_html` 为同源 HTML 动效（卡片内嵌播放）；复用走 OpenMotion `export_html_composition` / seek-HTML → Remotion（服务 PORT=7010，用前探活）。
- **白模库**（白模形式）：标准化动作骨架，先定节奏再套风格；目前仅方法论卡，待积累。

每张卡带可复用提示词片段；创作时挑 3–5 张混搭，裂变新风格方案。`search_cards(library=风格库|动效库|白模库)` 按库过滤；`add_card(library=…, preview_html=本机HTML路径)` 收录动效。

## 视频类型维度（category=视频类型，默认归风格库）

「视频类型」是一类视频的**整套配方卡**（如治愈系、口播讲解），是创作入口：用户说「做一条治愈系视频」→ 先 `search_cards(category=视频类型, query=治愈)` 拿配方卡 → 按卡内关联子卡与技能开工。

**AI 新增类型的约定**（用户给样片/描述新类型时）：
1. 解析样片提炼配方：画风、配色、运镜、动效、节奏、排版等子卡先按普通维度入库（带帧图可视化）；
2. 再建一张类型卡：`add_card(category=视频类型, name=类型名)`，`description` 写配方要素+分镜节奏+关联技能名（如 healing-video-studio），`tags` 含技能名与各子卡名（方便检索串联），`prompt_snippet` 写类型级英文提示词，`media_path` 挂样片关键帧；
3. `source` 写清样片出处。类型卡与子卡靠 tags/名称互相引用，不新增表结构。

## 带货视频维度（category=带货视频，默认归风格库）

「带货视频」是**已做成的带货成片及其对标**的参考卡（抖音带货短剧 / 种草短片），跟「视频类型」平级，是独立分类：
用户说「做一条带货视频」→ 先 `search_cards(category=带货视频)` 看已有成片/对标（看结构、钩子、节奏、画面配方），
再按 `douyin-daihuo-video` 技能的通用方法论（`references/hit-video-formula.md`）动手——**案例只作参考，不照抄**。

- 1 张卡 = 1 支片子：`media_path` 挂成片 mp4（卡片内嵌 `<video controls autoplay muted loop>`：**直接在卡片上就能播放**——点画面播放/暂停、控制条开声音、拖进度；竖版视频按 contain 完整显示，不裁），`tags` 写品类/风格/关键配方（如 悬疑微缩剧、六段公式、逐句字幕、价格卡），
  `description` 写「时长·画幅·段落骨架·钩子·画面语法」，`prompt_snippet` 写这类片的英文配方提示词，`source` 写清出处。
- 要附分镜图、关键帧、逐句稿 → `add_files(card_id, [...] )` 挂到同一张卡。**卡片上的关联文件区可点开**：视频 = `▶ 文件名` 按钮 → 播放器弹层（带声音、controls）；图片 = 缩略图 → 点开放大；文档 = 胶囊 → 在资源管理器里选中该文件。编辑弹窗的文件列表里每行有「▶ 播放 / 放大」和「查看」（= 在资源管理器里打开所在文件夹并选中）。
- `search_cards` / `get_card` 的每行现在带 `files: [{id,name,url,size,kind}]`（kind = video | image | html | audio | file），卡片附件区就是靠它渲染的。
- **不收无字幕底片**：入库只放成片（带叠层/字幕的版本），无叠层的干净底片不入库（用户 2026-12-26 定）。
- 管理页首页有「带货视频 · 整套配方」页签（与「视频类型」并列），见 `data-lib="__sales__"`。

## 何时用

- 用户有视频/图像创作需求，想参考已有风格、运镜、动效 → 先 `visual_library__search_cards` 查库，再基于卡内 `prompt_snippet` 组装生成提示词。
- 用户发来参考视频/图片/文章说「收进素材库」 → 解析出维度、名称（中英）、标签、视觉要点、提示词片段，用 `visual_library__add_card` / `visual_library__batch_add_cards` 入库；本机媒体文件路径可直接传 `media_path`（自动复制进插件）。
- 用户要新风格方案 → `visual_library__compose_mix(card_ids=[...], goal=...)` 拿 `data.brief`，据此生成 2–3 个方案与完整提示词，最后 `visual_library__save_mix` 存档。

## 芯片里有什么

| 芯片 | body 内容 | 怎么用 |
|------|-----------|--------|
| `素材卡·{name}` | 单卡字段 + `card_id=N` | 直接引用该卡创作；需要完整字段时 `get_card(card_id)` |
| `混搭上下文·N张卡` | compose_mix 生成的完整 brief（含各卡提示词片段与要求） | 按 brief 要求裂变方案 → 输出完整生成提示词 → `save_mix(title, card_ids, brief, result_prompt)` 存档 |
| `混搭方案·{title}` | 存档的 brief + 最终提示词 | 继续迭代或以 result_prompt 直接对接视频/图像生成技能（runninghub / bailian 等） |
| 点选元素 `@ext:visual_library/el:` | 宿主截图 + DOM 摘要 | 卡片元素上有 `data-card-id`；对应 `get_card` 读取 |

## 工具速查（全部 action，行在 data.rows / data.card）

- `search_cards(query, category, limit)`：中英文关键词均可；category ∈ 视频类型/带货视频/风格/运镜/光照/动效/转场/配色/构图/字体/节奏/其他。
- `get_card(card_id)` / `library_stats()`
- `add_card(name, name_en, category, tags, description, prompt_snippet, media_path, source)`：同分类同名 = 覆盖更新。
- `batch_add_cards(cards=[...])`：一次最多 100 张。
- `update_card(card_id, ...只传要改的字段)` / `delete_card(card_id)`（删除前向用户确认）。
- `add_files(card_id, paths)`：给卡关联文件，paths 可为单个本机路径、路径数组或文件夹（递归，跳过隐藏项）。**文件一律复制进插件存储**，PC 原路径被清理不影响；单文件≤200MB、单次≤200个。`list_files(card_id)` 查关联（url 为插件内同源地址）；`delete_file(file_id)` 解除关联并删插件副本（不碰 PC 原文件，删除前向用户确认）。
- `reveal_file(url | file_id | card_id)`：在系统资源管理器里打开并选中该文件（管理页所有「查看」按钮都走它；iframe 里 `target=_blank` 打不开，别再写外链）。
- `compose_mix(card_ids, goal)`：id 数组、逗号分隔或名称均可；至少 2 张，推荐 3–5。
- `save_mix(title, card_ids, brief, result_prompt)` / `list_mixes(limit)`

## 约定

- 提示词片段建议保留英文技法词（生成模型对英文技法词响应更稳），描述用中文。
- 收录时写清 `source` 出处，方便回溯。
- 混搭生成方案后务必 `save_mix` 存档——这是用户的沉淀资产。
- 管理页与 Agent 共用同一 SQLite 库，人工修改实时可见；不要缓存旧检索结果跨轮复用。
