"""RunningHub AI 应用 · HappyWan 标准参考生视频（2136051583078191106）口播数字人。

应用节点（apiCallDemo 返回的 nodeId / fieldName）：
  2  LoadImage            图01  参考图（人物）
  6  LoadAudio            音频01 参考音频（配音切片：音色 + 口播内容）
  8  PrimitiveStringMultiline 提示词（HappyWan 高级公式：概要 / 参考素材绑定 / 整体设定 / 声音设定 / 分镜设计 / 负向提示）
  1  RH_AlibabaHappywanStandardReferenceToVideo  duration / resolution / aspectRatio / referenceTaskType / outputFormat / watermark / skip_error
  100 PrimitiveBoolean   提示词补全
  101 PrimitiveBoolean   生成原声

参数默认（2026-12-27 用户定策，同 skills/user/douyin-daihuo-video §0 与 references/happywan-standard.md）：
  - 单段时长 ≤ 30 秒（官方支持 45s，但实测 18 分钟+ 未出 → 不用）
  - 分辨率默认 480p（≈0.38 元/秒；720p ≈0.75 元/秒；1080p 更贵）
  - 声音：BGM（无歌词器乐垫底，第 1 秒持续到最后一秒）+ 环境底音 + 台词「」+ 语气<> + 音效{}
    写法与三条硬规则见 douyin-daihuo-video/references/happywan-bgm-sound.md
  - 提示词引用（v0.30.6 · HappyWan 官方 Prompt 指南）：图片按上传顺序写 @图1..@图N、音频写 @音频1；
    多张参考图直接占 LoadImage 图01..图N 槽位（不再拼参考板）
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

APP_ID = "2136051583078191106"
RESOLUTIONS = ("480p", "720p", "1080p")
DEFAULT_RESOLUTION = "480p"
MAX_SEC = 30          # 单段时长上限：官方支持 45 秒但太慢（实测 18 分钟+ 未出）→ 约定 ≤30 秒
MIN_SEC = 2
DUR_OPTIONS = [str(x) for x in range(MIN_SEC, MAX_SEC + 1)]
ASPECT_MAP = {
    "9:16": "9:16", "16:9": "16:9", "1:1": "1:1", "3:4": "3:4", "4:3": "4:3", "21:9": "21:9",
}

# v0.30.6 多参考图直传：图N（1~50）→ 应用 LoadImage 节点 nodeId
# （与 apiCallDemo / input/happywan_schema.json 一致：图01=2、图02=9、图03=13 … 图50=60）
IMAGE_NODE_IDS = ["2", "9"] + [str(x) for x in range(13, 61)]
MAX_IMAGES = len(IMAGE_NODE_IDS)

# 默认 BGM / 环境底音（happywan-bgm-sound.md §3 题材配乐表：对话科普 / 轻量种草 → 拨弦、木琴、钟琴、轻快鼓 90–115 BPM）
DEFAULT_BGM = "轻快不吵闹的器乐垫底：拨弦 + 木琴，约 95 BPM，五声调式，好奇、轻快"
DEFAULT_AMBIENT = "与画面场景一致的低音量环境底噪（室内轻响 / 室外风声）"
_BGM_OFF = ("none", "off", "0", "no", "false", "无", "不要", "不加", "关闭")

_MARK_RE = re.compile(r"【[^】]{0,12}】")


def clean_dialogue(text: str) -> str:
    return _MARK_RE.sub("", str(text or "")).strip().replace("\n", " ")


def duration_opt(sec: float) -> str:
    """把秒数落到应用可选的整数时长（2~30 的字符串；45s 太慢不用）。"""
    need = int(float(sec or 0) + 0.999)
    need = max(MIN_SEC, min(MAX_SEC, need))
    return str(need)


def aspect_of(rh_aspect: str) -> str:
    s = str(rh_aspect or "").strip()
    for k, v in ASPECT_MAP.items():
        if s.startswith(k):
            return v
    return "9:16"


def _tc(sec: float) -> str:
    """秒 → mm:ss（带小数时 mm:ss.s）。"""
    sec = max(0.0, float(sec or 0))
    m = int(sec // 60)
    s = sec - m * 60
    if abs(s - round(s)) < 0.05:
        return f"{m:02d}:{int(round(s)):02d}"
    return f"{m:02d}:{s:04.1f}"


def _sfx_clean(sfx: Any) -> str:
    """sfx 字段里混进来的 BGM/配乐 描述剔掉（BGM 归【声音设定】，{} 里只放画面里真实存在的声源）。"""
    parts = [x.strip() for x in re.split(r"[,，;；]+", str(sfx or "")) if x.strip()]
    keep = [x for x in parts if ("BGM" not in x.upper() and "配乐" not in x and "音乐" not in x)]
    return "，".join(keep)


def _trim(text: Any) -> str:
    """去首尾空白 + 去掉结尾的逗号/句号/分号（拼进模板不出现「。；」这种叠标点）。"""
    return str(text or "").strip().rstrip("。.；;，, ")


def bgm_enabled(bgm: Any) -> bool:
    """bgm 设置是否为「要配乐」：留空 = 内置默认 BGM；传 none/off/0/无/不要 = 不加配乐。"""
    return str(bgm if bgm is not None else "").strip().lower() not in _BGM_OFF


def build_prompt(*, duration: float, dialogue: str, scene: str = "", action: str = "",
                 subject: str = "", title: str = "", bgm: str = "", sfx: str = "",
                 aspect: str = "9:16", tone: str = "") -> str:
    """按 douyin-daihuo-video 的 HappyWan 高级公式写单段（单镜）提示词（一段一版、独立完整）。

    结构固定六段：
      【概要】一句话：这段讲什么、什么调性
      【参考素材绑定】@图1＝人物（参考什么、不参考什么）；@音频1＝口播配音（官方 @ 引用）
      【整体设定】画幅 / 画风 / 一致项 / 声线 / 无字幕无可读文字
      【声音设定】BGM（主题+乐器+约BPM+调式，第 1 秒持续到最后一秒、无歌词无人声演唱、音量低于人声）/ 环境底音 / 声音主次
      【分镜设计】[00:00–00:15] 镜头1 景别+动作+运镜 + 台词「」 + 语气<> + 音效{}
      【负向提示】无字幕无水印、不要歌词/人声演唱/旁白、不要多余人、不换脸不变服装、不切镜

    bgm 留空 = 内置默认 BGM；none/off/0/无/不要 = 不要配乐。sfx 留空 = 默认环境底音。
    """
    dur = max(1.0, float(duration or 10.0))
    who = _trim(subject) or "出镜主角"
    place = _trim(scene) or "沿用 @图1 人物身后的环境，背景陈设、光线与 @图1 一致"
    act = _trim(action) or "双手自然交叠放在身前，说话时偶尔抬手做讲解手势，表情自信放松"
    line = clean_dialogue(dialogue)
    goal = (title or "").strip() or "真人口播短片"
    asp_txt = "竖屏 9:16" if aspect == "9:16" else f"{aspect} 画幅"
    bgm_on = bgm_enabled(bgm)
    bgm_raw = str(bgm if bgm is not None else "").strip()
    bgm_desc = (bgm_raw if (bgm_raw and bgm_on) else "") or DEFAULT_BGM
    amb = str(sfx or "").strip() or DEFAULT_AMBIENT
    tone_w = (tone or "").strip() or "自然口语"
    tc_end = _tc(dur)

    if bgm_on:
        sound = (
            "【声音设定】\n"
            f"- BGM：{bgm_desc}；从本段第 1 秒持续到最后一秒，不中断、不渐弱到静音；无歌词、无人声演唱；音量低于人声，不遮盖对白。\n"
            f"- 环境底音：{amb}，全程不断。\n"
            "- 声音主次：台词清晰最突出 ＞ 关键音效 ＞ BGM。\n"
        )
        shot_tail = "BGM 第 0 秒进入，持续到段尾不淡出。"
        neg_bgm = ""
    else:
        sound = (
            "【声音设定】\n"
            "- BGM：本段不要配乐，只有人声与环境底音。\n"
            f"- 环境底音：{amb}，全程不断。\n"
            "- 声音主次：台词清晰最突出 ＞ 关键音效 ＞ 环境底音。\n"
        )
        shot_tail = "全程不要配乐。"
        neg_bgm = "不要配乐、不要背景音乐；"

    return (
        f"【概要】{dur:.0f} 秒 {asp_txt} 真人口播短片《{goal}》，单镜不切镜，口型与 @音频1 严格同步。\n"
        "【参考素材绑定】\n"
        f"- @图1＝出镜人物：{who}；只参考 @图1 人物的五官、发型、服装与配饰，不参考 @图1 原背景。\n"
        "- @音频1＝口播配音：音色、语速、台词内容全部以 @音频1 为准。\n"
        "【整体设定】\n"
        f"{asp_txt} 画幅；场景：{place}；人物：@图1 人物半身中景、平视机位、固定机位、人物居中；"
        "风格：实拍写实、真实电影摄影质感、自然光、柔和胶片颗粒；"
        "全片同一人物、同一服装、同一场景，跨镜一致；无字幕、无水印、无任何可读文字。\n"
        + sound
        + "【分镜设计】\n"
        f"[00:00–{tc_end}] 镜头1｜半身中景·平视·固定机位：@图1 人物正对镜头自然说话，{act}；"
        f"口型紧贴 @音频1，用 @音频1 的声音说：「{line}」<{tone_w}>。{shot_tail}\n"
        "【负向提示】\n"
        f"不要字幕、不要水印、不要任何可读文字；{neg_bgm}不要歌词、不要人声演唱、不要旁白解说、不要喜庆锣鼓 / 短视频神曲；"
        "不要出现画面外的多余人；不换脸、不变年龄、不变服装；不切镜。\n"
    )


def image_node_id(idx: int) -> str:
    """第 idx 张参考图（1 基 = 图N）→ RunningHub 应用 LoadImage 节点 nodeId。"""
    return IMAGE_NODE_IDS[int(idx) - 1]


def submit_overrides(*, image_name: str = "", audio_name: str = "", prompt: str, duration_opt: str,
                     resolution: str = DEFAULT_RESOLUTION, aspect: str = "9:16",
                     enhance: bool = False, generate_audio: bool = True,
                     image_names: list[str] | None = None) -> dict[str, dict[str, str]]:
    """组 RunningHub AI 应用的节点覆盖（v0.30.6：多参考图按上传顺序直传 图01..图N）。

    image_names：按顺序上传后的参考图文件名列表 → 依次写入 LoadImage 图01(node 2)、图02(node 9)、图03(node 13)…
    （= 官方提示词 @图1..@图N 的编号顺序）；只传 image_name（旧调用）→ 写到图01(node 2)。
    """
    res = resolution if resolution in RESOLUTIONS else DEFAULT_RESOLUTION
    dur = str(duration_opt)
    if dur.isdigit() and int(dur) > MAX_SEC:
        dur = str(MAX_SEC)
    names = [str(x).strip() for x in (image_names or []) if str(x or "").strip()]
    if not names and str(image_name or "").strip():
        names = [str(image_name).strip()]
    ov: dict[str, dict[str, str]] = {
        "6": {"audio": audio_name},
        "8": {"value": prompt},
        "1": {
            "duration": dur, "resolution": res, "aspectRatio": aspect,
            "referenceTaskType": "reference", "outputFormat": "mp4",
            "watermark": "false", "skip_error": "false",
        },
        "100": {"value": "true" if enhance else "false"},
        "101": {"value": "true" if generate_audio else "false"},
    }
    for i, nm in enumerate(names[:MAX_IMAGES]):
        ov[IMAGE_NODE_IDS[i]] = {"image": nm}
    return ov


# ------------------------------------------------------------------ 分镜模式（v0.26.0）：单镜提示词

# 实测单价（元/秒，happywan-standard.md §2）：480p ≈0.38（2s=0.76 元）｜720p 0.75（8s=6 元）｜1080p 未实测，按 720p×2 估
PRICE_PER_SEC = {"480p": 0.38, "720p": 0.75, "1080p": 1.5}

_ROLE_PHRASE = {
    "character": "五官、发型、服装与配饰（不参考它自己的背景）",
    "first_frame": "场景、构图与光线",
    "ref": "主体外观（人物 / 道具）",
    "empty_shot": "环境氛围",
    "detail": "细节质感",
    "proof": "主体与细节",
}


def _role_phrase(role: str) -> str:
    return _ROLE_PHRASE.get(str(role or "").strip(), "主体与场景")


def _ref_line(tag: str, ref: dict[str, Any]) -> str:
    """参考素材绑定一行（官方 @图N 写法）：对象 + 参考什么 + 哪些不参考。tag 形如「@图1」。"""
    cap = _trim(ref.get("caption")) or "素材"
    desc = _trim(ref.get("desc"))
    role = _role_phrase(str(ref.get("role") or ""))
    body = f"{tag}＝「{cap}」" + (f"：{desc}" if desc else "")
    return f"- {body}；参考它的{role}。"


_CELL_NAMES = {1: ["图1"], 2: ["左格", "右格"], 3: ["左格", "中格", "右格"], 4: ["左一", "左二", "右二", "右一"]}


def _cell_name(i: int, n: int) -> str:
    names = _CELL_NAMES.get(n) or [f"第{k + 1}格" for k in range(n)]
    return names[i]


def build_segment_prompt(*, seg_no: int, seg_total: int, duration: float, aspect: str = "9:16", title: str = "",
                         shots: list[dict[str, Any]] | None = None,
                         refs: list[dict[str, Any]] | None = None,
                         bgm: str = "", ambient: str = "", board: bool = False,
                         use_ref_voice: bool = True, gen_sfx: bool = True,
                         voice_ref: bool = False, voice_name: str = "") -> str:
    """分镜模式 v0.30.6 · 段（生成任务）提示词：一次 HappyWan 任务覆盖 1~N 个连续镜头（≤30 秒）。

    严格按 HappyWan 官方《视频生成 Prompt 指南》：
      - 素材引用按上传顺序：@图1..@图N / @音频1（不再写「图1」「音频1」不带 @，也不再用参考板）
      - 六段公式：概要 / 参考素材绑定 / 整体设定 / 声音设定 / 分镜设计 / 负向提示
      - 绑定写清「对象 + 参考什么 + 哪些不参考」；【分镜设计】每镜写明本镜参考的 @图N
      - 声音：台词「」、语气<>、音效{}；音色参考写「（@音频1 音色）说：「…」」+「说话音色参考 @音频1，不使用原台词、音乐或其他声音」

    shots：段内镜头（按时间顺序）[{idx, t0, t1, shot_size, camera, action, light, dialogue, speaker, performance,
           sfx, ref_tags}]，t0/t1 是**段内相对秒**；ref_tags = 本镜参考的 @图N 列表（来自镜头 ref_materials）。
    refs：参考图（按上传顺序 = @图1..@图N；段内场景图去重全部保留，最后是角色设定图）；board 参数仅兼容旧调用（已忽略）。
    bgm 留空 = 内置默认 BGM；none/off/0/无 = 不要配乐。ambient 留空 = 默认环境底噪。
    use_ref_voice=False：本段不用参考音色（音频1＝静音、无台词）；gen_sfx=False：不要音效 / 环境底音。
    v0.32.0：TTS 已移除 —— @音频1 只有一种写法：**音色参考**（绑定音色的参考音频样本，不是录好的台词），
           只参考音色、台词由模型按提示词里的「」念出（官方写法：只参考音色 / 音色参考 @音频1）；voice_name＝音色名（写进提示词）。
           voice_ref 参数仅为兼容旧调用保留，已忽略（有 use_ref_voice 即走音色参考）。
    """
    dur = max(1.0, float(duration or 2.0))
    shots = list(shots or [])
    refs = list(refs or [])
    asp_txt = "竖屏 9:16" if aspect == "9:16" else f"{aspect} 画幅"
    bgm_on = bgm_enabled(bgm)
    bgm_raw = str(bgm if bgm is not None else "").strip()
    bgm_desc = (bgm_raw if (bgm_raw and bgm_on) else "") or DEFAULT_BGM
    amb = _trim(ambient) or DEFAULT_AMBIENT
    goal = _trim(title) or "实拍短视频"

    # ---- 参考素材绑定（官方 @图N，按上传顺序）
    bind: list[str] = []
    if refs:
        bind = [_ref_line(f"@图{i + 1}", r) for i, r in enumerate(refs)]
    else:
        bind = ["- 无参考图：全片按画面描述生成。"]
    any_line = any(clean_dialogue(s.get("dialogue")) for s in shots) if use_ref_voice else False
    vn = _trim(voice_name) or "绑定音色"
    vref = bool(use_ref_voice)      # v0.32.0：TTS 已移除，@音频1 一律是「音色参考」
    if not use_ref_voice:
        bind.append("- 音频1＝静音（本段不用参考音色：不要出现人声口播、不要有对白）。")
    elif any_line:
        bind.append(f"- @音频1＝音色参考（「{vn}」的声音样本）：只参考说话音色（音高、共鸣、咬字质感），"
                    "不使用 @音频1 的原台词、音乐或其他声音；本段台词一律以下方「」为准，由模型念出。")
    else:
        bind.append("- @音频1＝音色参考（备用）：本段无台词，不要出现人声口播、不要有对白，也不要照搬 @音频1 里的任何声音。")

    # ---- 分镜设计：每镜一行（段内相对时间码 + 本镜 @图N 引用）
    lines: list[str] = []
    for i, sh in enumerate(shots):
        lt0 = max(0.0, float(sh.get("t0") or 0.0))
        lt1 = max(lt0 + 0.5, float(sh.get("t1") or (lt0 + 2.0)))
        sz = _trim(sh.get("shot_size")) or "中景/平视"
        cam = _trim(sh.get("camera")) or "固定机位"
        act = _trim(sh.get("action")) or "主体在场景中自然活动"
        lgt = _trim(sh.get("light"))
        line = clean_dialogue(sh.get("dialogue")) if use_ref_voice else ""
        perf = _trim(sh.get("performance"))
        sfx_txt = _sfx_clean(sh.get("sfx")) if gen_sfx else ""
        speaker = str(sh.get("speaker") or "").strip()
        tags = [str(x).strip() for x in (sh.get("ref_tags") or []) if str(x).strip()]
        ref_part = ("（参考 " + "、".join(tags) + "）") if tags else ""
        if line:
            who = "画面中的人物" if speaker == "博主出镜口播" else ("人物" if speaker != "画外音旁白" else "")
            if speaker == "画外音旁白":
                said = "画外音旁白（说话人不在画面里）用 @音频1 的音色说"
            else:
                said = f"{who}（@音频1 音色）说"
            voice = f"{said}：「{line}」" + (f"<{perf}>" if perf else "")
        else:
            voice = "本镜无台词：不要出现人声口播、不要有对白"
        parts = [f"[{_tc(lt0)}–{_tc(lt1)}] 镜头{int(sh.get('idx') or (i + 1))}{ref_part}｜{sz}·{cam}：{act}"]
        if lgt:
            parts.append(f"光线：{lgt}")
        parts.append(voice + (f"{{{sfx_txt}}}" if sfx_txt else ""))
        ln = "；".join(parts) + "。"
        if i == len(shots) - 1:
            ln += "BGM 第 0 秒进入，持续到段尾不淡出。" if bgm_on else "全程不要配乐。"
        lines.append(ln)

    # ---- 声音设定
    if bgm_on:
        bgm_line = (f"- BGM：同一段 BGM 主题贯穿全片——{bgm_desc}；从本段第 1 秒持续到最后一秒，不中断、不渐弱到静音；"
                    "无歌词、无人声演唱；音量低于人声，不遮盖对白。\n")
        neg_bgm = ""
    else:
        bgm_line = "- BGM：本段不要配乐，只有人声与环境底音。\n" if gen_sfx else "- BGM：本段不要配乐，只有人声。\n"
        neg_bgm = "不要配乐、不要背景音乐；"
    if gen_sfx:
        amb_line = f"- 环境底音：{amb}，全程不断。\n"
        mix_line = ("- 声音主次：台词清晰最突出 ＞ 关键音效 ＞ BGM。\n" if bgm_on
                    else "- 声音主次：台词清晰最突出 ＞ 关键音效 ＞ 环境底音。\n")
        neg_sfx = ""
    else:
        amb_line = "- 环境底音：本段不要任何音效、不要环境底音。\n"
        mix_line = "- 声音主次：台词清晰最突出 ＞ BGM。\n" if bgm_on else "- 声音主次：台词清晰最突出。\n"
        neg_sfx = "不要音效、不要环境音；"
    voice_line = (f"- 人声：全部台词用 @音频1 的音色（{vn}）念出；每句在所属镜头内念完，语速自然、吐字清楚。\n"
                  if (vref and any_line) else "")
    sound = "【声音设定】\n" + bgm_line + amb_line + mix_line + voice_line

    first_idx = int(shots[0].get("idx") or 1) if shots else 1
    last_idx = int(shots[-1].get("idx") or first_idx) if shots else first_idx
    sync_txt = "口型与台词同步；台词用 @音频1 的音色念出。\n" if any_line else "无台词。\n"
    head = (f"【概要】第 {int(seg_no)} 段（共 {int(seg_total)} 段），{dur:.1f} 秒 {asp_txt} 实拍短视频《{goal}》片段，"
            f"共 {len(shots)} 个镜头（镜头 {first_idx}–{last_idx}）。镜头之间硬切、不叠化、不用转场特效；"
            + sync_txt)
    neg_voice = _neg_voice("画外音旁白" if any(str(s.get("speaker") or "") == "画外音旁白" and clean_dialogue(s.get("dialogue")) for s in shots) else "")
    return (
        head
        + "【参考素材绑定】\n" + "\n".join(bind) + "\n"
        "【整体设定】\n"
        f"{asp_txt} 画幅；风格：实拍写实、真实电影摄影质感、自然光、柔和胶片颗粒；"
        "同一场景内的陈设、光线与人物外观跨镜一致；同一参考图用于多个镜头时，必须改变景别、机位、构图与动作，不得复刻同一画面；"
        "无字幕、无水印、无任何可读文字。\n"
        + sound
        + "【分镜设计】\n" + "\n".join(lines) + "\n"
        "【负向提示】\n"
        f"不要字幕、不要水印、不要任何可读文字；{neg_bgm}{neg_sfx}{neg_voice}{'；不要复述 @音频1 的原台词' if (vref and any_line) else ''}；"
        "不要重复机位与构图、不要同一画面反复出现；不要出现画面外的多余人；不换脸、不变年龄、不变服装；不要叠化、不要花哨转场。\n"
    )


def build_shot_prompt(*, idx: int, total: int, duration: float, aspect: str = "9:16", title: str = "",
                      shot_size: str = "", camera: str = "", action: str = "", evidence: str = "",
                      light: str = "", dialogue: str = "", speaker: str = "", performance: str = "",
                      sfx: str = "", refs: list[dict[str, Any]] | None = None,
                      bgm: str = "", ambient: str = "", board: bool = False,
                      use_ref_voice: bool = True, gen_sfx: bool = True,
                      voice_ref: bool = False, voice_name: str = "") -> str:
    """单镜兼容包装（旧签名 → build_segment_prompt，段内只有 1 个镜头）。"""
    title2 = (title or "") + (f"：{evidence}" if evidence else "")
    return build_segment_prompt(
        seg_no=idx, seg_total=total, duration=duration, aspect=aspect, title=title2,
        shots=[{"idx": idx, "t0": 0.0, "t1": float(duration or 2.0), "shot_size": shot_size, "camera": camera,
                "action": action, "light": light, "dialogue": dialogue, "speaker": speaker,
                "performance": performance, "sfx": sfx}],
        refs=refs, bgm=bgm, ambient=ambient, board=board, use_ref_voice=use_ref_voice, gen_sfx=gen_sfx,
        voice_ref=voice_ref, voice_name=voice_name,
    )


def _neg_voice(speaker: str) -> str:
    """负向里的声音句：画外音旁白镜本来就要旁白 → 不写「不要旁白解说」（会自相矛盾）。"""
    if str(speaker or "").strip() == "画外音旁白":
        return "不要歌词、不要人声演唱、不要喜庆锣鼓 / 短视频神曲"
    return "不要歌词、不要人声演唱、不要旁白解说、不要喜庆锣鼓 / 短视频神曲"


def make_ref_board(paths: list[Path], out_path: Path, cell: int = 900) -> Path:
    """多参考图兜底：拼 1×N 素材参考板（每格 cell×cell，contain 留白）。返回 out_path。"""
    from PIL import Image

    n = max(1, len(paths))
    board = Image.new("RGB", (cell * n, cell), (245, 245, 245))
    for i, p in enumerate(paths):
        with Image.open(p) as im:
            im.load()
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            k = min(cell / float(w), cell / float(h))
            nw, nh = max(1, int(w * k)), max(1, int(h * k))
            im2 = im.resize((nw, nh))
            board.paste(im2, (i * cell + (cell - nw) // 2, (cell - nh) // 2))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    board.save(out_path, "JPEG", quality=92)
    return out_path
