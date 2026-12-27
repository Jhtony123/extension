"""llm_skills — talk_studio 插件内 LLM 技能加载器（不暴露给 Desktop Agent，只给插件代码用）。

目录约定（每个子目录 = 一个技能）：
    llm_skills/<skill>/SKILL.md         front matter + system 提示词正文（唯一提示词源）
    llm_skills/<skill>/variants/*.md    可选变体；compose(name, variant="x") 追加到正文末尾
    llm_skills/<skill>/schemas/*.json   可选输出 JSON 结构；front matter 写 schema: schemas/x.json 时附到末尾
    llm_skills/<skill>/examples/*.json  可选 few-shot / golden case（v0.23 起新技能使用）
    llm_skills/_shared/common_rules.md  公共纪律；front matter 写 shared: true 才附加

用法：
    import llm_skills as ls
    sk = ls.compose("rewrite", variant="markers_on")
    sk["system"]        # 最终 system 提示词
    sk["temperature"]   # 来自 front matter
    sk["tag"]           # "rewrite@1.0.0"（带变体时 "rewrite@1.0.0+markers_on"），写进 tasks.result_json 便于追溯

纪律：
- 插件内所有 LLM system 提示词只写在这里；actions.py 不再内联长提示词字符串。
- 改提示词必须 bump front matter 的 version（config.json 的 version 同步 bump）。
- 用户「补充要求 / extra」只拼在 user message 末尾，不回写 SKILL.md。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
SHARED = ROOT / "_shared"
_FRONT_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.S)
_CACHE: dict[tuple[str, str], dict[str, Any]] = {}


def _scalar(raw: str) -> Any:
    v = raw.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        return v[1:-1]
    low = v.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    try:
        return float(v) if any(ch in v for ch in ".eE") else int(v)
    except ValueError:
        return v


def _front(text: str) -> tuple[dict[str, Any], str]:
    m = _FRONT_RE.match(text)
    if not m:
        return {}, text.strip()
    meta: dict[str, Any] = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#") or ":" not in line:
            continue
        k, _, rest = line.partition(":")
        meta[k.strip()] = _scalar(rest)
    return meta, text[m.end():].strip()


def list_skills() -> list[str]:
    """列出全部 LLM 技能（下划线开头的共享目录不算）。"""
    return sorted(p.parent.name for p in ROOT.glob("*/SKILL.md") if not p.parent.name.startswith("_"))


def reload_all() -> None:
    """清缓存（改了 SKILL.md 后再调一次即可，不必重启进程）。"""
    _CACHE.clear()


def compose(name: str, *, variant: str = "", extra: str = "") -> dict[str, Any]:
    """读取技能并拼出最终 system 提示词。

    返回 {name, version, model, temperature, system, tag(, variant)}。
    system = SKILL.md 正文
           + (_shared/common_rules.md，仅当 front matter shared: true)
           + (schema 文件内容，仅当 front matter 写了 schema)
           + (variants/<variant>.md)
           + extra
    """
    key = (str(name or "").strip(), str(variant or "").strip())
    sk = _CACHE.get(key)
    if sk is None:
        d = ROOT / key[0]
        skill_md = d / "SKILL.md"
        if not skill_md.is_file():
            raise FileNotFoundError(f"llm_skills 缺少技能：{key[0]}/SKILL.md")
        meta, body = _front(skill_md.read_text(encoding="utf-8"))
        parts: list[str] = [body]
        if meta.get("shared") is True:
            shared_md = SHARED / "common_rules.md"
            if shared_md.is_file():
                parts.append(shared_md.read_text(encoding="utf-8").strip())
        schema_rel = str(meta.get("schema") or "").strip()
        if schema_rel:
            sp = d / schema_rel
            if sp.is_file():
                parts.append("【输出 JSON 结构】\n" + sp.read_text(encoding="utf-8").strip())
        sk = {
            "name": str(meta.get("name") or key[0]),
            "version": str(meta.get("version") or "0"),
            "model": str(meta.get("model") or ""),
            "temperature": float(meta.get("temperature", 0.7)),
            "system": "\n\n".join(p for p in parts if p),
        }
        sk["tag"] = f"{sk['name']}@{sk['version']}"
        _CACHE[key] = sk
    out = dict(sk)
    if key[1]:
        vp = ROOT / key[0] / "variants" / f"{key[1]}.md"
        if not vp.is_file():
            raise FileNotFoundError(f"llm_skills 缺少变体：{key[0]}/variants/{key[1]}.md")
        out["system"] = out["system"] + "\n" + vp.read_text(encoding="utf-8").strip()
        out["variant"] = key[1]
        out["tag"] = f"{sk['tag']}+{key[1]}"
    if str(extra or "").strip():
        out["system"] = out["system"] + "\n\n" + str(extra).strip()
    return out
