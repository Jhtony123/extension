"""llm_skills — talk_studio 插件内 LLM 技能包（不暴露给 Desktop Agent）。

    import llm_skills as ls
    sk = ls.compose("rewrite", variant="markers_on")   # -> {system, temperature, model, tag, ...}

约定见 README.md；加载逻辑见 loader.py。
"""
from .loader import ROOT, compose, list_skills, reload_all

__all__ = ["ROOT", "compose", "list_skills", "reload_all"]
