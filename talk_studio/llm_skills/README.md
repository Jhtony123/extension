# llm_skills — 插件内 LLM 技能（不暴露给 Desktop Agent）

这里放的是**插件自己在页面交互时调用大模型用的 system 提示词**（DeepSeek 文案类 / 将来 qwen-vl 视觉类）。
和 `skills/`（给 Desktop Agent 读的操作技能，公开名 `ext_talk_studio__*`）是两套东西：

| | `skills/` | `llm_skills/` |
|---|---|---|
| 读者 | Desktop Agent（对话里读 SKILL.md） | 插件代码（`ls.compose(name)["system"]`） |
| 登记 | config.json 的 `skills` 数组 | **不登记**，不对外 |
| 内容 | 怎么用工具、什么门、什么顺序 | 角色 + 硬规则 + 输出格式（提示词正文） |

## 目录

```
llm_skills/
├─ __init__.py           # from .loader import compose, list_skills, reload_all
├─ loader.py             # 加载器（front matter 解析 + 变体/schema/共享纪律拼接 + 缓存）
├─ _shared/common_rules.md   # 公共纪律；SKILL.md front matter 写 shared: true 才附加
├─ rewrite/              # 文案改写（变体 markers_on / markers_off）
│  ├─ SKILL.md
│  └─ variants/markers_on.md, markers_off.md
├─ humanize/   SKILL.md  # 去 AI 味（humanizer-zh）
├─ titles/     SKILL.md  # 标题话题
├─ video_prompt/ SKILL.md # 数字人口播单镜镜头提示词（口播模式）
└─ illustrate/ SKILL.md  # 口播配图提示词
```

## SKILL.md 格式

```markdown
---
name: rewrite
version: 1.0.0
description: 一句话说明（只给人看）
model: deepseek-flash
temperature: 0.85
shared: false
schema: schemas/script.json   # 可选；写了就把该文件附在 system 末尾
---
（正文 = system 提示词）
```

## 用法

```python
import llm_skills as ls
sk = ls.compose("rewrite", variant="markers_on")
sv.deepseek_chat([{"role": "system", "content": sk["system"]}, ...],
                 temperature=sk["temperature"], model=sk["model"] or None)
# 追溯：tasks.result_json 里写 {"skill": sk["tag"]}  → "rewrite@1.0.0+markers_on"
```

- `compose()` 拼接顺序：SKILL.md 正文 →（shared:true）`_shared/common_rules.md` →（有 schema）schema →（有 variant）`variants/<variant>.md` → `extra`
- `ls.list_skills()` 列技能；`ls.reload_all()` 清缓存（改了 SKILL.md 后不用重启）
- 变量 / 风格等动态内容放 **user message**，不放 SKILL.md

## 纪律

1. **SSOT**：插件里所有 LLM system 提示词只写在 `llm_skills/`；`actions.py` 不内联长提示词字符串。
2. 改提示词 → bump 本文件 front matter 的 `version`，`config.json` 的 `version` 同步 bump。
3. 用户「补充要求 / extra」只拼在 user message 末尾，不回写 SKILL.md。
4. 新技能（v0.23+：material_analyst / script_director / shot_prompt_writer / script_critic / dialogue_humanizer）：
   `shared: true`，带 `schemas/*.json`，带 `examples/golden/*.json` 做结构断言回归。
