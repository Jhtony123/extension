"""talk_studio 分镜模式（storyboard）脚本规范：校验 / 归一化 / shots 行转换。

纯函数、不碰 DB / 网络。被 actions.gen_script / update_script / list_shots 调用。

script 结构（与 llm_skills/script_director/schemas/script.json 一致）：
{
  "title": "分镜标题",
  "total_sec": 15,
  "aspect": "9:16",
  "structure": [{"no": 1, "name": "门头", "desc": "…", "ref_materials": ["m:14"]}],
  "shots": [{
      "idx": 1, "t0": 0.0, "t1": 2.4, "dur": 2.4,
      "scene_no": 1, "scene_name": "门头",
      "shot_size": "大远景/平视", "camera": "固定机位微推",
      "action": "…", "evidence": "[B01] …", "light": "…",
      "ref_materials": ["m:14"], "ref_voice": "m:21",
      "speaker": "画外音旁白", "dialogue": "…",
      "performance": "…", "sfx": "…"
  }]
}
"""
from __future__ import annotations

import json
import re
from typing import Any

ROLES = ("first_frame", "ref", "empty_shot", "detail", "proof")
SPEAKERS = ("画外音旁白", "博主出镜口播", "无人声")
MIN_SHOT_SEC = 1.5
MAX_SHOT_SEC = 10.0
CHARS_PER_SEC = 3.5          # 台词字数上限：每秒最多 3.5 字（不含标点；v0.30.0 由 4.5 收紧）
DUR_TOL = 0.35               # 总时长允许误差（秒）
SHOT_MIN_DEFAULT = 1.5

_PUNCT = re.compile(r"[\s，。、！？；：,.!?;:\"'“”‘’（）()《》【】\[\]—\-…~·]")
_REF_PREFIX = re.compile(r"^(?:m:|img:|mat:|image:|image_|id:)", re.I)


# ------------------------------------------------------------------ 小工具

def dialogue_chars(text: Any) -> int:
    """台词字数（不含标点/空白/括号）。"""
    return len(_PUNCT.sub("", str(text or "")))


def dialogue_limit(dur: float) -> int:
    """该镜时长允许的最大台词字数（每秒 3.5 字；v0.30.0 由 4.5 收紧）。"""
    return max(1, int(float(dur or 0) * CHARS_PER_SEC + 1e-6))


def parse_ref_ids(v: Any) -> list[int]:
    """把 "m:3" / ["m:3", "4"] / [3] / "3,4" 统一成去重 int 列表。"""
    if v is None or v == "":
        return []
    if isinstance(v, (int, float)):
        v = [v]
    elif isinstance(v, str):
        s = v.strip()
        if s.startswith("["):
            try:
                v = json.loads(s)
            except Exception:  # noqa: BLE001
                v = re.split(r"[,，;；\s]+", s)
        else:
            v = re.split(r"[,，;；\s]+", s)
    out: list[int] = []
    for x in v or []:
        if isinstance(x, dict):
            x = x.get("id") or x.get("material_id") or ""
        s = _REF_PREFIX.sub("", str(x).strip())
        if s.isdigit():
            n = int(s)
            if n and n not in out:
                out.append(n)
    return out


def ref_label(n: int) -> str:
    return f"m:{int(n)}"


def _s(v: Any, n: int = 400) -> str:
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()[:n]


def _num(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _err(code: str, message: str, shot_idx: int = 0) -> dict[str, Any]:
    return {"code": code, "message": message, "shot_idx": int(shot_idx or 0)}


# ------------------------------------------------------------------ 归一化（时长适配）

def _fit_durations(durs: list[float], target: float, lo: float, hi: float) -> list[float]:
    """把各镜时长按比例缩放到总和 = target，且每镜落在 [lo, hi]；返回 1 位小数列表。"""
    n = len(durs)
    if n == 0:
        return []
    d = [min(hi, max(lo, float(x))) for x in durs]
    for _ in range(8):
        s = sum(d)
        if s <= 0 or abs(s - target) <= 0.02:
            break
        k = target / s
        d = [min(hi, max(lo, x * k)) for x in d]
    # 整数位取 1 位小数后再把残差补给有余量的镜头（从后往前）
    d = [round(x, 1) for x in d]
    diff = round(target - sum(d), 1)
    guard = 0
    while abs(diff) >= 0.05 and guard < 2 * n + 2:
        guard += 1
        moved = False
        for i in range(n - 1, -1, -1):
            room = (hi - d[i]) if diff > 0 else (d[i] - lo)
            if room <= 0.04:
                continue
            step = round(min(abs(diff), room), 1) * (1 if diff > 0 else -1)
            if abs(step) < 0.05:
                continue
            d[i] = round(d[i] + step, 1)
            diff = round(diff - step, 1)
            moved = True
            if abs(diff) < 0.05:
                break
        if not moved:
            break
    return d


# ------------------------------------------------------------------ 文案质检（v0.30.0 爆款口播 v2）

_ABS_TERMS = ("唯一", "顶级", "极致", "极品", "国家级", "天花板", "封神", "全网最低", "史上最", "独家", "仅此一家",
              "必喝", "闭眼入", "无脑冲", "绝对", "100%", "最好", "最佳", "最强", "最低价", "最高", "最香", "最便宜", "最正宗")
_ABS_PATTERNS = (
    re.compile(r"(?:全城|全市|全国|全网|全行业|行业|销量|排名|口碑|人气|评分)\s*第[一1]"),
    re.compile(r"第[一1](?:名|好|名次|品牌|贵)"),
    re.compile(r"最[好香佳强便宜贵低正]"),
)
# v0.31.0：拆两档 —— 经营事实（error claim_not_in_source）/ 产品属性（warning experience_claim，素材卡有就放行）
_CLAIM_WORDS = ("外带", "带走", "打包", "堂食", "外卖", "预订", "团购", "优惠", "免费", "折扣", "人均", "座位", "排队", "限量")
_EXPERIENCE_CLAIMS = ("现磨", "现打", "现做", "现烤", "手工", "0添加", "0 添加", "无糖", "提神", "解乏")
# v0.31.0 生活流探店：第一人称试吃体验词（允许写口感/香味/嚼劲）
_EXPERIENCE_WORDS = ("口感", "味道", "嚼劲", "香", "糯", "脆", "嫩", "弹", "脱骨", "吸汁", "挂汁", "入味", "多汁",
                     "软烂", "酥", "鲜", "甜", "辣", "酸", "糯叽叽", "扎实", "细腻")
_PRODUCT_STOP = {"主推", "主推点", "卖点", "产品", "商品", "口播", "台词", "镜头", "画面", "强调", "突出", "体现",
                 "重点", "介绍", "展示", "用户", "要求", "希望", "一下", "我们", "可以", "这个", "那个"}
_BANNED_OPENING = re.compile(r"^(先别|今天|大家好|带大家|跟着我|这家|这扇|街边|藏在|位于|这是|这里是)")
# v0.32.1 时间 / 天色冲突（素材卡是白天，action/light 却写成傍晚/夜色）
_TOD_WORDS = ("傍晚", "黄昏", "暮色", "夜色", "夜晚", "深夜", "午夜", "华灯", "月亮")
_VISUAL_WORDS = ("背景", "前景", "旁边", "左边", "右边", "浮在", "摆在", "镜头", "特写", "门头", "窗边", "画面")
_EVIDENCE_WEAK = re.compile(r"^\[B\d+\]\s*(交代|展示|呈现|描绘|表现)")
_SENT_SPLIT = re.compile(r"[，。！？；,.!?;…]+")
_SENT_SPLIT_WS = re.compile(r"[\s，。！？；,.!?;…]+")   # 分句（含空白）：统计体验句/承接句用


def _cjk_len(s: Any) -> int:
    return len(_PUNCT.sub("", str(s or "")))


def _bigrams(s: Any) -> set[str]:
    x = _PUNCT.sub("", str(s or ""))
    return {x[i:i + 2] for i in range(len(x) - 1)} if len(x) > 1 else set()


def _product_candidates(text: Any) -> list[str]:
    """从主推点/补充文本里取「保守」的关键词候选：≥2 字的中文连续片段（整段 ≤8 字才收，长句跳过避免误报）。"""
    out: list[str] = []
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", str(text or "")):
        if run in _PRODUCT_STOP or not (2 <= len(run) <= 8):
            continue
        if run not in out:
            out.append(run)
    return out


def _check_dialogue_quality(shots: list[dict[str, Any]], errors: list[dict[str, Any]], warnings: list[dict[str, Any]],
                            *, material_texts: list[str] | None = None, extra_text: str = "",
                            selling_point: str = "",
                            material_roles: dict[int, list[str]] | None = None) -> None:
    """v0.31.0 文案质检（爆款口播 v3 / 生活流探店）：台词要像对一个人说的爆款口播，不是看图写解说词。

    - error：绝对化用语 / 经营事实编造（素材卡没有的外带·堂食·座位…）/ 描写式开场 / 钩子太长（>16 字）
    - warning：复述画面（dialogue≈action/evidence）/ 画面词 / 长句 / 数字来源 / evidence 弱 / 押韵对仗 / 同字长连排 / 无「你」/ 纸杯瓷杯冲突
      + 产品属性（现磨·手工·无糖…）experience_claim / 互动缺失 interaction_missing / 产品过早 product_too_early /
        体验句不足 experience_missing / 流程承接句过多 lifeflow_overuse
    """
    blob = " ".join(str(x) for x in (material_texts or [])) + " " + str(extra_text or "")
    check_src = material_texts is not None
    all_dlg = ""
    for sh in shots:
        idx = int(sh["idx"])
        dlg = str(sh.get("dialogue") or "")
        n = _cjk_len(dlg)
        if not dlg:
            continue
        all_dlg += dlg + " "
        hit = [w for w in _ABS_TERMS if w in dlg] + [m.group(0) for pt in _ABS_PATTERNS for m in pt.finditer(dlg)]
        if hit:
            errors.append(_err("absolute_term", f"镜头 {idx} 台词有绝对化/违规用语 {hit}：删掉，换成可核验的事实", idx))
        if check_src:
            bad = [w for w in _CLAIM_WORDS if w in dlg and w not in blob]
            if bad:
                errors.append(_err("claim_not_in_source",
                                   f"镜头 {idx} 台词写了素材卡里没有的 {bad}（画面物件≠经营事实：纸杯≠可外带、磨豆机≠现磨、窗框≠有座）：删掉或照素材卡原词写", idx))
            exp_bad = [w for w in _EXPERIENCE_CLAIMS if w in dlg and w not in blob]
            if exp_bad:
                warnings.append(_err("experience_claim",
                                     f"镜头 {idx} 台词出现产品属性词 {exp_bad} 但素材卡没有写：只能写第一人称口感体验，别替产品下属性结论", idx))
        if idx == 1:
            if _BANNED_OPENING.match(dlg):
                errors.append(_err("hook_banned_opening",
                                   f"首镜台词「{dlg[:16]}」是描写式开场（先别/今天/大家好/街边…）：改成疑问 / 反常识 / 冲突 / 数字 / 共鸣 / 生活流 钩子", idx))
            if n > 16:
                errors.append(_err("hook_too_long", f"首镜钩子 {n} 字 > 16 字：砍短到 16 字以内", idx))
        # 只跟 action（画面描述）比：v0.30 的 evidence 本身写成「观众知道：___」= 台词要交付的信息，拿它比必然重合
        dg = _bigrams(dlg)
        eg = _bigrams(str(sh.get("action") or ""))
        if dg and eg:
            ov = len(dg & eg) / float(len(dg))
            if ov > 0.35:
                warnings.append(_err("dialogue_echoes_evidence",
                                     f"镜头 {idx} 台词在复述画面 action（重合 {ov:.0%}）：台词要写观众看画面不知道的东西", idx))
        vw = [w for w in _VISUAL_WORDS if w in dlg]
        if vw:
            warnings.append(_err("dialogue_visual_words", f"镜头 {idx} 台词出现画面词 {vw}：这是看图说话，不是口播", idx))
        for part in _SENT_SPLIT.split(dlg):
            if _cjk_len(part) > 14:
                warnings.append(_err("sentence_too_long", f"镜头 {idx} 单句「{part[:18]}」超过 14 字：口播要短句", idx))
                break
        if check_src:
            for num in re.findall(r"\d+", dlg):
                if num not in blob:
                    warnings.append(_err("number_not_in_source", f"镜头 {idx} 台词数字「{num}」在素材卡里找不到：只照抄 text_in_image", idx))
        if _EVIDENCE_WEAK.match(str(sh.get("evidence") or "")):
            warnings.append(_err("evidence_weak",
                                 f"镜头 {idx} evidence「{str(sh.get('evidence') or '')[:18]}」是「交代/展示…」式画面复述：改成「观众知道：___」", idx))
        lim = dialogue_limit(sh.get("dur") or 0)
        if n > float(sh.get("dur") or 0) * 3.0 and n <= lim:
            warnings.append(_err("dialogue_dense", f"镜头 {idx} 台词 {n} 字偏密（> 时长×3.0）：宁短勿长", idx))
    dl = [(int(sh["idx"]), _cjk_len(sh.get("dialogue")), str(sh.get("dialogue") or "")) for sh in shots if sh.get("dialogue")]
    # ---- v0.32.0 参考图错配：博主出镜口播镜必须用「人物 / 开场」类素材（usable_as 含 ref 或 first_frame）
    if material_roles:
        for sh in shots:
            if str(sh.get("speaker") or "").strip() != "博主出镜口播":
                continue
            bad_ids: list[int] = []
            for mid in parse_ref_ids(sh.get("ref_materials") or []):
                roles = [str(x).strip().lower() for x in (material_roles.get(mid) or []) if str(x).strip()]
                if not roles:
                    continue      # 素材卡没标 usable_as：无法判定，不误报
                if "ref" not in roles and "first_frame" not in roles:
                    bad_ids.append(mid)
            if bad_ids:
                ms = "、".join("m:%d" % x for x in bad_ids)
                warnings.append(_err("ref_role_mismatch",
                                     f"镜头 {int(sh['idx'])} 用的是细节/空镜素材 {ms}，不是人物或开场素材：出镜口播镜请用 first_frame / ref 素材",
                                     int(sh["idx"])))
        # ---- v0.32.2 首尾同一张 first_frame：首镜用过的开场图不再给最后一镜
        if len(shots) >= 2:
            def _first_frames(sh: dict[str, Any]) -> set[int]:
                out: set[int] = set()
                for mid in parse_ref_ids(sh.get("ref_materials") or []):
                    roles = [str(x).strip().lower() for x in (material_roles.get(mid) or []) if str(x).strip()]
                    if "first_frame" in roles:
                        out.add(mid)
                return out
            ff0, ff1 = _first_frames(shots[0]), _first_frames(shots[-1])
            same = sorted(ff0 & ff1)
            if same:
                ms = "、".join("m:%d" % x for x in same)
                warnings.append(_err("first_frame_reused_last",
                                     f"首镜（镜头 {int(shots[0]['idx'])}）和末镜（镜头 {int(shots[-1]['idx'])}）都用了开场素材 {ms}："
                                     "首镜用过的 first_frame 不要再给最后一镜，换一张带人物 / ref 的素材", int(shots[-1]["idx"])))
    # ---- v0.32.2 同一镜里语义重复（同一段台词里同一个体验词说了两遍 / 前后半句同义）
    for sh in shots:
        dlg = str(sh.get("dialogue") or "")
        if not dlg:
            continue
        parts = [p.strip() for p in _SENT_SPLIT_WS.split(dlg) if p.strip()]
        if len(parts) < 2:
            continue
        seen: dict[str, int] = {}
        dup = ""
        for p in parts:
            for w in _EXPERIENCE_WORDS:
                if w in p:
                    seen[w] = seen.get(w, 0) + 1
        for w, cnt in seen.items():
            if cnt >= 2 and not dup:
                dup = w
        if dup:
            warnings.append(_err("dialogue_repeat_in_shot",
                                 f"镜头 {int(sh['idx'])} 同一段台词里「{dup}」说了两遍（{dlg[:24]}）：一句话只说一件事，删掉重复的半句", int(sh["idx"])))
    for a, b in zip(dl, dl[1:]):
        if a[1] >= 6 and a[1] == b[1] and a[2] and b[2] and a[2][-1] == b[2][-1]:
            warnings.append(_err("rhyme_couplet", f"镜头 {a[0]}/{b[0]} 台词字数相同+尾字相同（{a[1]} 字）：像顺口溜，打破对仗", b[0]))
    run = 1
    for a, b in zip(dl, dl[1:]):
        run = run + 1 if b[1] == a[1] else 1
        if run >= 3:
            warnings.append(_err("parallel_repeat", f"连续 {run} 镜台词都是 {b[1]} 字：句式同构，换句长", b[0]))
            break
    if all_dlg and not any(x in all_dlg for x in ("你", "您", "咱")):
        warnings.append(_err("no_audience", "全片台词没有一个「你/您/咱」：口播是对一个人说话，不是第三人称解说", 0))
    if "纸杯" in all_dlg and any(w in all_dlg for w in ("瓷杯", "陶瓷", "白瓷")) and "外带" not in blob:
        warnings.append(_err("vessel_conflict", "全片同时出现「纸杯」和「瓷杯」却没交代两种出品：说清堂食瓷杯/外带纸杯，或只用一种", 0))

    # ---- v0.31.0 生活流探店：必须有什么（互动 / 植入时点 / 体验句 / 承接句比例）
    # 主推点文本：优先 selling_point，其次 extra_text（兼容旧调用只传 extra_text）
    sp_text = str(selling_point or "").strip() or str(extra_text or "").strip()
    if all_dlg:
        # v0.32.0：除了「你们…？ / 你们…吗」，也认「你们…(啥|咋|什么|怎么|几|哪|谁|多少|是不是|有没有|要不要)」这类疑问词收尾
        has_inter = (bool(re.search(r"(?:你们|您)[^。！？!?]{0,16}[？?]", all_dlg))
                     or bool(re.search(r"(?:你们|您)[^。！？!?]{0,16}吗", all_dlg))
                     or bool(re.search(r"(?:你们|您)[^。！？!?]{0,16}(?:啥|咋|什么|怎么|几|哪|谁|多少|是不是|有没有|要不要)", all_dlg))
                     or any(w in all_dlg for w in ("去试", "试试", "试一下")))
        if not has_inter:
            warnings.append(_err("interaction_missing",
                                 "全片没有互动句：至少 1 处「你们…？」式提问，收尾给 1 个可执行动作（如「你们也去试一下」）", 0))
    if sp_text and shots:
        total = max(float(sh.get("t1") or 0) for sh in shots) or sum(float(sh.get("dur") or 0) for sh in shots)
        cands = _product_candidates(sp_text)
        if total > 0 and cands:
            for sh in shots:
                if float(sh.get("t0") or 0) >= total * 0.2:
                    break
                dlg = str(sh.get("dialogue") or "")
                hit_p = [w for w in cands if w in dlg]
                if hit_p:
                    warnings.append(_err("product_too_early",
                                         f"镜头 {int(sh['idx'])}（t0={float(sh.get('t0') or 0):g}s，全片前 20%）台词就出现主推点 {hit_p}："
                                         "产品/品牌首次出现不早于全片 20%，先以「我自带的/顺手/我最近爱上」身份引入", int(sh["idx"])))
                    break
        exp_n = 0
        for sh in shots:
            for part in _SENT_SPLIT_WS.split(str(sh.get("dialogue") or "")):
                if part and any(w in part for w in _EXPERIENCE_WORDS):
                    exp_n += 1
        if exp_n < 2:
            warnings.append(_err("experience_missing",
                                 f"有主推点但含体验词的台词只有 {exp_n} 句（<2）：补第一人称试吃体验句（口感/香味/嚼劲/糯/脆/嫩/脱骨/吸汁…）", 0))
    # 流程承接句占比：evidence 标注「承接/无事实断言」的镜头，或纯 2–6 字承接句
    sents: list[tuple[int, str, str]] = []
    for sh in shots:
        dlg = str(sh.get("dialogue") or "")
        if not dlg:
            continue
        ev = str(sh.get("evidence") or "")
        for part in _SENT_SPLIT_WS.split(dlg):
            p = part.strip()
            if _cjk_len(p) > 0:
                sents.append((int(sh["idx"]), p, ev))
    if len(sents) >= 3:
        flow = 0
        for _idx, p, ev in sents:
            if "承接" in ev or "无事实断言" in ev:
                # 承接镜里如果某句本身就是体验句/互动句，不算「水句」（否则整镜被一刀切高估）
                if not any(w in p for w in _EXPERIENCE_WORDS) and not re.search(r"[？?吗]", p):
                    flow += 1
                continue
            np = _cjk_len(p)
            if (2 <= np <= 6 and not any(w in p for w in _EXPERIENCE_WORDS)
                    and not any(w in p for w in _CLAIM_WORDS + _EXPERIENCE_CLAIMS)
                    and not re.search(r"[？?吗]", p) and not re.search(r"\d", p)
                    and not any(w in p for w in ("你", "您", "咱", "我"))):
                flow += 1
        ratio = flow / float(len(sents))
        if ratio > 0.45:
            warnings.append(_err("lifeflow_overuse",
                                 f"流程承接句 {flow}/{len(sents)} 句（{ratio:.0%}）> 45%：台词太水，把部分承接句换成体验句/卖点句/互动句", 0))

    # v0.32.1 时间 / 天色冲突：素材卡是白天（blob 里没有 傍晚/夜色…），action / light 却自己写成傍晚/暮色
    if check_src and not any(w in blob for w in _TOD_WORDS):
        for sh in shots:
            seg_txt = str(sh.get("action") or "") + " " + str(sh.get("light") or "")
            hit_tod = [w for w in _TOD_WORDS if w in seg_txt]
            if hit_tod:
                warnings.append(_err("time_of_day_conflict",
                                     f"镜头 {int(sh['idx'])} 的 action / light 写了 {hit_tod}，但素材卡是白天自然光："
                                     "时间与光线照抄素材卡 light，不许自创傍晚/夜色", int(sh["idx"])))
                break


# ------------------------------------------------------------------ 归一化（主入口）

def normalize_script(
    raw: Any,
    *,
    target_sec: float,
    max_shot_sec: float = MAX_SHOT_SEC,
    min_shot_sec: float = SHOT_MIN_DEFAULT,
    image_ids: Any = None,
    audio_ids: Any = None,
    default_voice_id: int = 0,
    aspect: str = "9:16",
    title_hint: str = "",
    material_texts: list[str] | None = None,
    extra_text: str = "",
    selling_point: str = "",
    material_roles: dict[int, list[str]] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """把 LLM 返回的 script 归一化成规范结构。

    返回 (script, errors, warnings)：
      - errors 非空 = 硬伤（需要 critic 修或报错）；script 仍返回（便于把当前稿回灌 critic）
      - warnings = 已自动修正的小问题（引用 id 去掉、缺省补全等）
    - material_roles（v0.32.0，可选）：素材 id → 素材卡 usable_as 列表（ref_role_mismatch 校验用；不传则跳过该项）
    """
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    img_ids = {int(x) for x in (image_ids or [])}
    aud_ids = {int(x) for x in (audio_ids or [])}
    target = float(target_sec or 0)
    lo = float(min_shot_sec or SHOT_MIN_DEFAULT)
    hi = float(max_shot_sec or MAX_SHOT_SEC)
    if hi < lo:
        lo, hi = hi, lo
    if not isinstance(raw, dict):
        return None, [_err("bad_json", "模型返回的不是 JSON 对象")], warnings
    raw_shots = raw.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        return None, [_err("no_shots", "shots 为空（至少要 1 个镜头）")], warnings

    # ---- structure
    structure: list[dict[str, Any]] = []
    raw_st = raw.get("structure")
    if isinstance(raw_st, list):
        for i, st in enumerate(raw_st[:6]):
            if isinstance(st, str):
                st = {"name": st}
            if not isinstance(st, dict):
                continue
            refs = [x for x in parse_ref_ids(st.get("ref_materials") or st.get("refs")) if x in img_ids][:3]
            no = int(_num(st.get("no") or st.get("scene_no") or (i + 1), i + 1))
            structure.append({"no": no, "name": _s(st.get("name") or f"场景{no}", 24),
                              "desc": _s(st.get("desc") or st.get("description"), 120),
                              "ref_materials": [ref_label(x) for x in refs]})

    # ---- shots
    shots: list[dict[str, Any]] = []
    ev_seen: dict[str, int] = {}
    t_run = 0.0
    for i, rs in enumerate(raw_shots):
        if not isinstance(rs, dict):
            continue
        idx = i + 1
        # 时长
        dur = 0.0
        t0r, t1r = _num(rs.get("t0"), -1), _num(rs.get("t1"), -1)
        if t0r >= 0 and t1r > t0r:
            dur = t1r - t0r
        elif _num(rs.get("dur") or rs.get("duration") or rs.get("sec"), 0) > 0:
            dur = _num(rs.get("dur") or rs.get("duration") or rs.get("sec"), 0)
        if dur <= 0:
            dur = 2.5
            warnings.append(_err("dur_default", f"镜头 {idx} 没写时长，按 2.5 秒处理", idx))
        dur_raw = dur
        dur = min(hi, max(lo, dur))
        if abs(dur - dur_raw) > 0.01:
            warnings.append(_err("dur_clamped", f"镜头 {idx} 时长 {dur_raw:.1f}s 超出 [{lo},{hi}]，已夹到 {dur:.1f}s", idx))

        # 参考图
        refs = parse_ref_ids(rs.get("ref_materials") or rs.get("refs") or rs.get("references"))
        bad = [x for x in refs if x not in img_ids]
        if bad:
            warnings.append(_err("invalid_ref_dropped", f"镜头 {idx} 引用了不存在的素材 {['m:'+str(x) for x in bad]}，已去掉", idx))
        refs = [x for x in refs if x in img_ids]
        if len(refs) > 2:
            warnings.append(_err("ref_too_many", f"镜头 {idx} 参考图超过 2 张，只留前 2 张", idx))
            refs = refs[:2]
        if not refs:
            errors.append(_err("shot_no_ref", f"镜头 {idx} 没有合法参考图：ref_materials 必须从素材 id 里选（可用：{sorted(img_ids)[:12]}）", idx))

        # 音色参考
        rv = parse_ref_ids(rs.get("ref_voice") or rs.get("ref_voice_material_id") or rs.get("voice_ref"))
        rv_id = rv[0] if rv else 0
        if rv_id and rv_id not in aud_ids:
            warnings.append(_err("invalid_voice_dropped", f"镜头 {idx} 的 ref_voice=m:{rv_id} 不是项目里的音频素材，已改用默认", idx))
            rv_id = 0
        if not rv_id and default_voice_id:
            rv_id = int(default_voice_id)
        if rv_id and rv_id not in aud_ids:
            rv_id = 0

        dialogue = _s(rs.get("dialogue") or rs.get("line") or rs.get("台词"), 300)
        speaker = _s(rs.get("speaker"), 20)
        if speaker not in SPEAKERS:
            speaker = "画外音旁白" if dialogue else "无人声"
        if not dialogue and speaker != "无人声":
            speaker = "无人声"
        if dialogue and speaker == "无人声":
            speaker = "画外音旁白"
            warnings.append(_err("speaker_fixed", f"镜头 {idx} 有台词但 speaker=无人声，已改为画外音旁白", idx))

        shot_size = _s(rs.get("shot_size") or rs.get("景别"), 40)
        camera = _s(rs.get("camera") or rs.get("运镜"), 40)
        action = _s(rs.get("action") or rs.get("画面与动作"), 240)
        evidence = _s(rs.get("evidence") or rs.get("信息任务"), 120)
        light = _s(rs.get("light") or rs.get("光线"), 60)
        performance = _s(rs.get("performance") or rs.get("表演"), 120)
        sfx = _s(rs.get("sfx") or rs.get("音效"), 80)

        miss = [k for k, v in (("shot_size", shot_size), ("camera", camera), ("action", action)) if not v]
        if miss:
            errors.append(_err("missing_field", f"镜头 {idx} 缺少字段：{', '.join(miss)}", idx))
        if not evidence:
            errors.append(_err("missing_evidence", f"镜头 {idx} 缺少 evidence（信息任务，格式 [B0x] …）", idx))
        else:
            key = evidence.split("]")[0].strip("[ ") if evidence.startswith("[") else ""
            if key:
                if key in ev_seen:
                    warnings.append(_err("evidence_duplicate", f"镜头 {idx} 的证据编号 [{key}] 与镜头 {ev_seen[key]} 重复", idx))
                ev_seen.setdefault(key, idx)

        sno = int(_num(rs.get("scene_no") or rs.get("scene") or 0, 0))
        sname = _s(rs.get("scene_name") or "", 24)
        shots.append({
            "idx": idx, "t0": 0.0, "t1": 0.0, "dur": round(dur, 1),
            "scene_no": sno, "scene_name": sname,
            "shot_size": shot_size, "camera": camera, "action": action, "evidence": evidence,
            "light": light, "ref_materials": [ref_label(x) for x in refs], "ref_voice": ref_label(rv_id) if rv_id else "",
            "speaker": speaker, "dialogue": dialogue, "performance": performance, "sfx": sfx,
        })
        t_run += dur

    if not shots:
        return None, [_err("no_shots", "shots 里没有可用的镜头对象")], warnings

    # ---- structure 兜底（没有 structure 就按镜头里的 scene 归并）
    st_nos = {s["no"] for s in structure}
    for sh in shots:
        if sh["scene_no"] not in st_nos:
            # 按名字找
            hit = next((s for s in structure if sh["scene_name"] and s["name"] == sh["scene_name"]), None)
            if hit:
                sh["scene_no"] = hit["no"]
            else:
                sh["scene_no"] = 0
    if not structure or any(sh["scene_no"] == 0 for sh in shots):
        groups: list[dict[str, Any]] = []
        for sh in shots:
            name = sh["scene_name"] or ""
            g = next((x for x in groups if (name and x["name"] == name) or (not name and x["no"] == sh["scene_no"])), None)
            if g is None:
                g = {"no": len(groups) + 1, "name": name or f"场景{len(groups) + 1}", "desc": "", "ref_materials": []}
                groups.append(g)
            for r in sh["ref_materials"]:
                if r not in g["ref_materials"] and len(g["ref_materials"]) < 3:
                    g["ref_materials"].append(r)
        # 有 structure 且能对上名字的，沿用原名
        for g in groups:
            if not g["name"] or g["name"].startswith("场景"):
                continue
        structure = groups
        for sh in shots:
            for g in structure:
                if (sh["scene_name"] and g["name"] == sh["scene_name"]) or (not sh["scene_name"] and sh["scene_no"] == g["no"]):
                    sh["scene_no"] = g["no"]
                    sh["scene_name"] = g["name"]
                    break
            else:
                sh["scene_no"] = 1
                sh["scene_name"] = structure[0]["name"]
    else:
        for sh in shots:
            if not sh["scene_name"]:
                sh["scene_name"] = next((s["name"] for s in structure if s["no"] == sh["scene_no"]), "")
    structure.sort(key=lambda x: x["no"])
    # 场景编号重排成 1..k
    remap = {s["no"]: i + 1 for i, s in enumerate(structure)}
    for s in structure:
        s["no"] = remap[s["no"]]
    for sh in shots:
        sh["scene_no"] = remap.get(sh["scene_no"], 1)

    # ---- 时长适配：必须能容纳目标时长
    n = len(shots)
    if target > 0 and (target > n * hi + 0.01 or target < n * lo - 0.01):
        errors.append(_err(
            "shot_count",
            f"{n} 个镜头容纳不了目标时长 {target:g}s：需 {n}×{lo:g}={n*lo:g}s ≤ {target:g}s ≤ {n}×{hi:g}={n*hi:g}s（请增/减镜头）",
        ))
        durs = [s["dur"] for s in shots]
    else:
        durs = _fit_durations([s["dur"] for s in shots], target, lo, hi) if target > 0 else [s["dur"] for s in shots]
        drift = round(target - sum(durs), 1) if target > 0 else 0.0
        if target > 0 and abs(drift) > DUR_TOL:
            errors.append(_err("duration_mismatch", f"镜头总时长 {sum(durs):.1f}s ≠ 目标 {target:g}s（差 {drift:+.1f}s）"))

    t = 0.0
    for sh, d in zip(shots, durs):
        sh["dur"] = round(float(d), 1)
        sh["t0"] = round(t, 1)
        t = round(t + sh["dur"], 1)
        sh["t1"] = t
    total = round(t, 1)

    # 台词字数按「适配后的最终时长」校验（先缩放时长，再判字数，避免误报）
    for sh in shots:
        if not sh["dialogue"]:
            continue
        n = dialogue_chars(sh["dialogue"])
        lim = dialogue_limit(sh["dur"])
        if n > lim:
            errors.append(_err(
                "dialogue_too_long",
                f"镜头 {sh['idx']} 台词 {n} 字 > 时长 {sh['dur']:.1f}s 允许的 {lim} 字（每秒最多 {CHARS_PER_SEC:g} 字）：删字或加时长",
                sh["idx"],
            ))
    if target > 0 and abs(total - target) > DUR_TOL:
        if not any(e["code"] in ("duration_mismatch", "shot_count") for e in errors):
            errors.append(_err("duration_mismatch", f"镜头总时长 {total:g}s ≠ 目标 {target:g}s"))

    # ---- v0.30.0 文案质检（爆款口播）：钩子 / 复述画面 / 押韵对仗 / 数字来源 / 经营事实
    _check_dialogue_quality(shots, errors, warnings, material_texts=material_texts, extra_text=extra_text,
                            selling_point=selling_point, material_roles=material_roles)

    script = {
        "title": _s(raw.get("title") or title_hint, 30) or title_hint or "分镜脚本",
        "total_sec": total,
        "aspect": aspect or str(raw.get("aspect") or "9:16"),
        "structure": structure,
        "shots": shots,
    }
    for k in ("angle", "hook_type", "hook_line"):
        v = _s(raw.get(k), 80)
        if v:
            script[k] = v
    return script, errors, warnings


# ------------------------------------------------------------------ DB 行 ⇄ script 镜头

SHOT_TEXT_FIELDS = ("shot_size", "camera", "action", "evidence", "light", "speaker", "dialogue", "performance", "sfx", "scene_name", "prompt", "engine", "task_id", "state", "file_name", "audio_file", "error")


def shot_from_row(row: dict[str, Any]) -> dict[str, Any]:
    """shots 表行 → script.shots[] 同构对象（附加 DB 状态字段）。"""
    def _jlist(v: Any) -> list[str]:
        if isinstance(v, list):
            return [str(x) for x in v]
        try:
            a = json.loads(str(v or "[]"))
            return [str(x) for x in a] if isinstance(a, list) else []
        except Exception:  # noqa: BLE001
            return []

    t0 = round(float(row.get("t0") or 0), 2)
    t1 = round(float(row.get("t1") or 0), 2)
    return {
        "id": int(row.get("id") or 0),
        "idx": int(row.get("idx") or 0),
        "t0": t0, "t1": t1, "dur": round(t1 - t0, 2),
        "scene_no": int(row.get("scene_no") or 0), "scene_name": str(row.get("scene_name") or ""),
        "shot_size": str(row.get("shot_size") or ""), "camera": str(row.get("camera") or ""),
        "action": str(row.get("action") or ""), "evidence": str(row.get("evidence") or ""),
        "light": str(row.get("light") or ""), "ref_materials": _jlist(row.get("ref_material_ids")),
        "ref_voice": ("m:" + str(row.get("ref_voice_material_id"))) if str(row.get("ref_voice_material_id") or "").strip() else "",
        "speaker": str(row.get("speaker") or ""), "dialogue": str(row.get("dialogue") or ""),
        "performance": str(row.get("performance") or ""), "sfx": str(row.get("sfx") or ""),
        "prompt": str(row.get("prompt") or ""),
        "state": str(row.get("state") or "pending"), "task_id": str(row.get("task_id") or ""),
        "audio_file": str(row.get("audio_file") or ""), "audio_dur": float(row.get("audio_dur") or 0),
        "file_name": str(row.get("file_name") or ""), "video_dur": float(row.get("duration") or 0),
        "error": str(row.get("error") or ""), "engine": str(row.get("engine") or ""),
    }


def shot_to_row_params(shot: dict[str, Any], project_id: int) -> tuple:
    """script.shots[] 对象 → INSERT 参数（不含 created_at/updated_at 占位）。"""
    refs = [x for x in (shot.get("ref_materials") or []) if str(x).strip()]
    rv = str(shot.get("ref_voice") or "").strip()
    rv_num = rv.split(":")[-1] if rv else ""
    return (
        project_id, int(shot.get("idx") or 0), float(shot.get("t0") or 0), float(shot.get("t1") or 0),
        int(shot.get("scene_no") or 0), str(shot.get("scene_name") or ""),
        str(shot.get("shot_size") or ""), str(shot.get("camera") or ""), str(shot.get("action") or ""),
        str(shot.get("evidence") or ""), str(shot.get("light") or ""), str(shot.get("speaker") or ""),
        str(shot.get("dialogue") or ""), str(shot.get("performance") or ""), str(shot.get("sfx") or ""),
        json.dumps(refs, ensure_ascii=False), rv_num,
        str(shot.get("prompt") or ""), "pending",
    )


SHOT_INSERT_SQL = (
    "INSERT INTO ext_talk_studio_shots(project_id, idx, t0, t1, scene_no, scene_name, shot_size, camera, action, "
    "evidence, light, speaker, dialogue, performance, sfx, ref_material_ids, ref_voice_material_id, prompt, state, "
    "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)"
)


def sync_shots(c: Any, project_id: int, script: dict[str, Any], now: str) -> int:
    """整表替换：删掉项目旧 shots，按 script 重新插入（state=pending）。返回插入条数。"""
    c.execute("DELETE FROM ext_talk_studio_shots WHERE project_id = ?", (project_id,))
    n = 0
    for shot in script.get("shots") or []:
        params = shot_to_row_params(shot, project_id) + (now, now)
        c.execute(SHOT_INSERT_SQL, params)
        n += 1
    return n


def script_from_base(base: dict[str, Any] | None, shots: list[dict[str, Any]]) -> dict[str, Any]:
    """用 DB 里的 shots 行重建 script 的 shots[]（保留 title/structure/aspect，重算 total_sec）。"""
    base = dict(base or {})
    clean = []
    for s in shots:
        clean.append({
            "idx": s.get("idx"), "t0": s.get("t0"), "t1": s.get("t1"), "dur": s.get("dur"),
            "scene_no": s.get("scene_no"), "scene_name": s.get("scene_name"),
            "shot_size": s.get("shot_size"), "camera": s.get("camera"), "action": s.get("action"),
            "evidence": s.get("evidence"), "light": s.get("light"),
            "ref_materials": s.get("ref_materials") or [], "ref_voice": s.get("ref_voice") or "",
            "speaker": s.get("speaker"), "dialogue": s.get("dialogue"),
            "performance": s.get("performance"), "sfx": s.get("sfx"),
            "prompt": s.get("prompt") or "",
        })
    total = round(sum(float(s.get("dur") or 0) for s in clean), 1) if clean else 0.0
    out = {
        "title": base.get("title") or "分镜脚本",
        "total_sec": total,
        "aspect": base.get("aspect") or "9:16",
        "structure": base.get("structure") or [],
        "shots": clean,
    }
    for k in ("skill", "model", "generated_at", "updated_at"):
        if base.get(k):
            out[k] = base.get(k)
    return out
