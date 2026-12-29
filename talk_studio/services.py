"""talk_studio 外部服务适配：DeepSeek 文案、百炼视觉（qwen3-vl）、RunningHub 视频应用。

Key 取值顺序（v0.32.0）：先读环境变量（Desktop 已注入进程 env）；env 为空时回落到
D:/DesktopAgent/data/config/settings.json（provider_keys / integration_keys）。
不把 Key 写入插件文件。

注意：本文件里的 TTS / 声音复刻 / 合成函数（cosyvoice_tts / qwen_tts / synth_tts /
enroll_voice / enroll_voice_qwen / download_voice_ref 等）自 v0.32.0 起已 deprecated，
插件内不再调用（分镜只走 HappyWan「音色参考」= 上传的参考音频样本），仅保留备用。
"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import wave
from pathlib import Path
from typing import Any

DASHSCOPE_BASE = "https://dashscope.aliyuncs.com/api/v1"
DEEPSEEK_BASE = "https://api.deepseek.com/v1"
DEEPSEEK_MODEL = "deepseek-flash"


_SETTINGS_PATH = Path(r"D:\DesktopAgent\data\config\settings.json")
_SETTINGS_CACHE: dict[str, Any] = {"mtime": None, "data": {}}


def _load_settings_json() -> dict[str, Any]:
    """读取 Desktop settings.json（按 mtime 缓存，读不到返回 {}）。"""
    try:
        mt = _SETTINGS_PATH.stat().st_mtime
    except OSError:
        return {}
    if _SETTINGS_CACHE.get("mtime") == mt:
        return _SETTINGS_CACHE.get("data") or {}
    try:
        data = json.loads(_SETTINGS_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        data = {}
    if not isinstance(data, dict):
        data = {}
    _SETTINGS_CACHE["mtime"] = mt
    _SETTINGS_CACHE["data"] = data
    return data


def _settings_key(section: str, *names: str) -> str:
    """从 settings.json 的 section（provider_keys / integration_keys）里按顺序取第一个非空 Key。"""
    sec = _load_settings_json().get(section)
    if not isinstance(sec, dict):
        return ""
    for n in names:
        v = sec.get(n)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def dashscope_key() -> str:
    return (
        os.environ.get("DASHSCOPE_PAYG_API_KEY")
        or os.environ.get("DASHSCOPE_API_KEY")
        or _settings_key("provider_keys", "dashscope_payg", "dashscope")
        or ""
    ).strip()


def deepseek_key() -> str:
    return (
        os.environ.get("DEEPSEEK_API_KEY")
        or _settings_key("provider_keys", "deepseek")
        or ""
    ).strip()


# ---------------------------------------------------------------- DeepSeek LLM

def deepseek_chat(messages: list[dict[str, str]], *, temperature: float = 0.8, timeout: int = 180,
                  model: str | None = None) -> str:
    """model 留空用 DEEPSEEK_MODEL；调用方一般传 llm_skills 技能 front matter 里的 model。"""
    key = deepseek_key()
    if not key:
        raise RuntimeError("未配置 DEEPSEEK_API_KEY（Desktop 设置 → 模型与 API Key）")
    payload = {"model": (model or DEEPSEEK_MODEL), "messages": messages, "temperature": temperature}
    req = urllib.request.Request(
        DEEPSEEK_BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    return (data["choices"][0]["message"].get("content") or "").strip()


# ---------------------------------------------------------------- 百炼 多模态（看素材图：qwen3-vl-plus）

VISION_BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
VISION_MODEL = "qwen3-vl-plus"


def image_size(path: Path) -> tuple[int, int]:
    """读图片宽高；读不到返回 (0, 0)。"""
    try:
        from PIL import Image

        with Image.open(path) as im:
            return int(im.size[0]), int(im.size[1])
    except Exception:  # noqa: BLE001
        return 0, 0


def _image_data_uri(path: Path, max_side: int = 1024) -> str:
    """图片压到最长边 ≤ max_side 的 JPEG data URI（省 token）；PIL 不可用或打不开时退回原文件 base64。"""
    try:
        import io

        from PIL import Image

        with Image.open(path) as im:
            im.load()
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            side = max(w, h)
            if side > max_side > 0:
                r = max_side / float(side)
                im = im.resize((max(1, int(w * r)), max(1, int(h * r))))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=85)
            raw = buf.getvalue()
        return "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    except Exception:  # noqa: BLE001
        raw = path.read_bytes()
        ctype = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        return f"data:{ctype};base64," + base64.b64encode(raw).decode("ascii")


def vision_chat(image_path: Path, system: str, user_text: str, *, model: str = "", temperature: float = 0.2,
                max_side: int = 1024, timeout: int = 120) -> str:
    """百炼多模态（DashScope OpenAI 兼容接口，默认 qwen3-vl-plus）看一张图，返回模型文本（一般要求是 JSON）。

    注意：这里不做 JSON 解析，由调用方解析；HTTP 错误抛 RuntimeError（带响应正文前 300 字）。
    """
    key = dashscope_key()
    if not key:
        raise RuntimeError("未配置百炼 API Key（DASHSCOPE_PAYG_API_KEY / DASHSCOPE_API_KEY）")
    p = Path(image_path)
    if not p.is_file():
        raise RuntimeError(f"图片不存在：{p.name}")
    uri = _image_data_uri(p, max_side)
    payload = {
        "model": (model or VISION_MODEL),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": uri}},
                {"type": "text", "text": user_text},
            ]},
        ],
        "temperature": temperature,
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        VISION_BASE + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:300]
        raise RuntimeError(f"视觉模型调用失败（HTTP {exc.code}）：{body}") from exc
    return (data["choices"][0]["message"].get("content") or "").strip()



# ---------------------------------------------------------------- 百炼 CosyVoice（deprecated v0.32.0：插件内已不调用）

def enroll_voice(name: str, audio_path: Path, model: str = "cosyvoice-v3.5-plus") -> str:
    """用参考音频创建一个克隆音色，返回 voice_id。"""
    key = dashscope_key()
    if not key:
        raise RuntimeError("未配置百炼 API Key（DASHSCOPE_PAYG_API_KEY）")
    raw = audio_path.read_bytes()
    if len(raw) > 10 * 1024 * 1024:
        raise RuntimeError("参考音频超过 10MB，请裁剪到 10MB 以内")
    ctype = mimetypes.guess_type(audio_path.name)[0] or "audio/mpeg"
    data_uri = f"data:{ctype};base64," + base64.b64encode(raw).decode("ascii")
    prefix = "talkst"
    payload = {
        "model": "voice-enrollment",
        "input": {
            "action": "create_voice",
            "target_model": model,
            "prefix": prefix,
            "url": data_uri,
        },
    }
    req = urllib.request.Request(
        DASHSCOPE_BASE + "/services/audio/tts/customization",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"声音复刻失败：{exc.read().decode('utf-8', 'replace')[:300]}") from exc
    voice_id = (data.get("output") or {}).get("voice_id")
    if not voice_id:
        raise RuntimeError(f"声音复刻未返回 voice_id：{json.dumps(data, ensure_ascii=False)[:300]}")
    return str(voice_id)


def split_tts_paragraphs(text: str) -> list[str]:
    """把文案按空行切段，去掉 markdown 符号；单段过长（>120 字）再按句号切。"""
    import re

    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"^\s*[#>*\-]+\s+", "", t, flags=re.M)
    t = t.replace("**", "").replace("`", "")
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n+", t) if p.strip()]
    out: list[str] = []
    for p in paras:
        if len(p) <= 120:
            out.append(p)
            continue
        sents = [s.strip() for s in re.split(r"(?<=[。！？!?])", p) if s.strip()]
        buf = ""
        for s in sents:
            if buf and len(buf) + len(s) > 100:
                out.append(buf)
                buf = s
            else:
                buf += s
        if buf:
            out.append(buf)
    return out or [t.strip()]

# 语气标记：写在文案里的【笑】【停顿】【轻声】…，TTS 层解析成真实的停顿/笑声/语气
# 注意：CosyVoice v3.5 不支持 SSML（<break>、[laughter] 会被原样念出来），所以由插件在
# 文本层切段、逐段换 instruction、段间插静音、在【笑】处插入同音色的"哈哈哈"短音频。
_LAUGH_TEXT, _LAUGH_INSTR = "哈哈哈。", "自然大笑三声，笑出声来。"
_SIGH_TEXT, _SIGH_INSTR = "唉。", "长叹一口气。"
_MARKER_RE = None


def parse_tts_script(text: str, *, pause_default_ms: int = 450) -> list[dict[str, Any]]:
    """把带标记的文案解析成顺序指令列表：
    {"kind":"say","text":...,"instr":"","rate":1.0} / {"kind":"pause","ms":...}
    / {"kind":"laugh"} / {"kind":"sigh"}
    """
    import re

    global _MARKER_RE
    if _MARKER_RE is None:
        _MARKER_RE = re.compile(r"【\s*(/?)(笑|叹气|停顿|停|轻声|重音|强调|快|慢)(?:\s*(\d+))?\s*】")
    items: list[dict[str, Any]] = []
    mods: set[str] = set()
    buf: list[str] = []

    def flush_out() -> None:
        s = "".join(buf).strip()
        buf.clear()
        if not s or not re.search(r"[0-9A-Za-z\u4e00-\u9fff]", s):
            return
        instr = ""
        rate = 1.0
        if "轻声" in mods:
            instr += "轻声地、压低音量说。"
        if "重音" in mods:
            instr += "这几个字加重语气强调。"
            rate *= 0.95
        if "快" in mods:
            rate *= 1.15
        if "慢" in mods:
            rate *= 0.9
        items.append({"kind": "say", "text": s, "instr": instr, "rate": round(rate, 3)})

    pos = 0
    for m in _MARKER_RE.finditer(text or ""):
        buf.append(text[pos:m.start()])
        pos = m.end()
        closing, name, num = m.group(1) == "/", m.group(2), m.group(3)
        if name in ("笑", "叹气") and not closing:
            flush_out()
            items.append({"kind": "laugh" if name == "笑" else "sigh"})
            continue
        if name in ("停顿", "停") and not closing:
            flush_out()
            ms = int(num) if num else int(pause_default_ms or 450)
            items.append({"kind": "pause", "ms": max(0, min(ms, 5000))})
            continue
        key = {"强调": "重音"}.get(name, name)
        flush_out()  # 语气开关切换处断开：前后文字用不同的语气合成
        if closing:
            mods.discard(key)
        else:
            mods.add(key)
    buf.append((text or "")[pos:])
    flush_out()
    return items


def _cosy_synth_once(*, model: str, voice: str, text: str, speech_rate: float, instruction: str | None):
    """单次合成，返回修正过 WAV 头的 wav bytes。"""
    from dashscope.audio.tts_v2 import AudioFormat, SpeechSynthesizer

    last_err: Exception | None = None
    for attempt in range(3):
        syn = SpeechSynthesizer(
            model=model,
            voice=voice,
            format=AudioFormat.WAV_24000HZ_MONO_16BIT,
            speech_rate=float(speech_rate or 1.0),
            instruction=(instruction or None),
            # 进程 env 里 DASHSCOPE_BASE_URL 指向 token-plan（聊天通道），
            # TTS 的 websocket 必须显式指回标准百炼域名，否则连接超时。
            url="wss://dashscope.aliyuncs.com/api-ws/v1/inference",
        )
        try:
            audio = syn.call(text)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            audio = None
        if audio:
            return _wav_fixed_bytes(audio)
        time.sleep(1.5)
    raise RuntimeError(
        ("配音返回空音频（连接超时，可重试）：" + str(last_err)[:200])
        if last_err
        else "配音返回空音频（请检查音色是否有效、文案是否为空）"
    )


def _trim_silence(pcm: bytes, params: tuple[int, int, int], thr: float = 0.004, pad_ms: int = 60) -> bytes:
    """剪掉一段 PCM 首尾的静音（逐段合成时避免多段静音叠加）。"""
    import numpy as _np

    nch, sw, fr = params
    if sw != 2 or not pcm:
        return pcm
    x = _np.frombuffer(pcm, dtype=_np.int16).astype(_np.float32) / 32768.0
    if nch > 1:
        x = x.reshape(-1, nch).mean(axis=1)
    win = max(1, int(fr * 0.02))
    env = _np.sqrt(_np.convolve(x * x, _np.ones(win) / win, "same"))
    idx = _np.where(env > thr)[0]
    if idx.size == 0:
        return pcm
    pad = int(fr * pad_ms / 1000.0)
    a = max(0, int(idx[0]) - pad)
    b = min(len(x), int(idx[-1]) + pad)
    if nch > 1:
        return pcm[a * nch * 2:b * nch * 2]
    return pcm[a * 2:b * 2]


def _wav_fixed_bytes(data: bytes) -> bytes:
    """百炼流式 WAV 的 RIFF/data 长度是占位值，改写成真实长度。"""
    b = bytearray(data)
    if len(b) < 44 or bytes(b[0:4]) != b"RIFF" or bytes(b[8:12]) != b"WAVE":
        return bytes(b)
    pos = bytes(b).find(b"data", 12)
    if pos < 0:
        return bytes(b)
    size = len(b)
    b[4:8] = (size - 8).to_bytes(4, "little")
    b[pos + 4:pos + 8] = (size - (pos + 8)).to_bytes(4, "little")
    return bytes(b)


def cosyvoice_tts(
    *,
    voice_id: str,
    text: str,
    out_path: Path,
    model: str = "cosyvoice-v3.5-plus",
    speech_rate: float = 1.0,
    instruction: str = "",
    pause_ms: int = 0,
) -> float:
    """合成配音，写出 WAV(24k mono 16bit)，返回时长（秒）。

    - instruction：CosyVoice 语气指令（≤128 字）
    - pause_ms：段落之间静音毫秒数（0 = 不加）
    - 文案中的【笑】【叹气】【停顿】【轻声】…【/轻声】【重音】…【/重音】【快】【慢】标记会被解析执行
    """
    import io
    import wave as _wave

    key = dashscope_key()
    if not key:
        raise RuntimeError("未配置百炼 API Key（DASHSCOPE_PAYG_API_KEY）")
    import dashscope

    dashscope.api_key = key
    base_instr = str(instruction or "").strip()
    paras = split_tts_paragraphs(text)
    seq: list[dict[str, Any]] = []
    for idx, para in enumerate(paras):
        if idx > 0 and pause_ms and pause_ms > 0:
            seq.append({"kind": "pause", "ms": int(pause_ms)})
        seq.extend(parse_tts_script(para, pause_default_ms=int(pause_ms) if pause_ms else 450))
    if not any(x["kind"] == "say" for x in seq):
        raise RuntimeError("文案为空（去掉语气标记后没有可朗读的文字）")

    params: tuple[int, int, int] | None = None
    parts: list[tuple[str, Any]] = []  # ("pcm", bytes) | ("gap", ms)
    for it in seq:
        k = it["kind"]
        if k == "pause":
            parts.append(("gap", it["ms"]))
            continue
        if k == "laugh":
            txt, add_instr = _LAUGH_TEXT, _LAUGH_INSTR
        elif k == "sigh":
            txt, add_instr = _SIGH_TEXT, _SIGH_INSTR
        else:
            txt, add_instr = it["text"], it.get("instr", "")
        instr = "".join(x for x in (base_instr, add_instr) if x)[:128] or None
        rate = float(speech_rate or 1.0) * float(it.get("rate", 1.0))
        raw = _cosy_synth_once(model=model, voice=voice_id, text=txt, speech_rate=rate, instruction=instr)
        with _wave.open(io.BytesIO(raw), "rb") as w:
            if params is None:
                params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            fr_ = w.readframes(w.getnframes())
        fr_ = _trim_silence(fr_, params)
        parts.append(("pcm", fr_))

    assert params is not None
    nch, sw, fr = params
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with _wave.open(str(out_path), "wb") as w:
        w.setnchannels(nch)
        w.setsampwidth(sw)
        w.setframerate(fr)
        for kind, val in parts:
            if kind == "gap":
                w.writeframes(b"\x00" * int(fr * nch * sw * (val / 1000.0)))
            else:
                w.writeframes(val)
    return wav_duration(out_path)


# ---------------------------------------------------------------- Qwen-Audio-TTS（deprecated v0.32.0：插件内已不调用）

# 百炼 TTS 模型目录（设置页「配音模型」/ 素材库「克隆音色模型」下拉用）。
# 注意：voice_id 与模型绑定，换模型要用同一段录音重新复刻音色。
TTS_MODEL_OPTIONS: list[tuple[str, str]] = [
    ("cosyvoice-v3.5-plus", "CosyVoice v3.5 Plus（声音复刻 · 高保真）"),
    ("cosyvoice-v3.5-flash", "CosyVoice v3.5 Flash（声音复刻 · 快）"),
    ("cosyvoice-v3-plus", "CosyVoice v3 Plus"),
    ("cosyvoice-v3-flash", "CosyVoice v3 Flash"),
    ("cosyvoice-v2", "CosyVoice v2"),
    ("qwen-audio-3.1-tts-plus", "Qwen-Audio-TTS 3.1 Plus（百炼最新 · 声音复刻 · 高保真）"),
    ("qwen-audio-3.1-tts-flash", "Qwen-Audio-TTS 3.1 Flash（百炼最新 · 声音复刻 · 快）"),
    ("qwen-audio-3.0-tts-plus", "Qwen-Audio-TTS 3.0 Plus"),
    ("qwen-audio-3.0-tts-flash", "Qwen-Audio-TTS 3.0 Flash"),
]


def is_qwen_tts(model: str) -> bool:
    return str(model or "").strip().lower().startswith("qwen-audio") or str(model or "").strip().lower().startswith("qwen-tts") or str(model or "").strip().lower().startswith("qwen3-tts")


def tts_model_family(model: str) -> str:
    """模型家族（qwen / cosyvoice）：同家族内可换型号复用同一个克隆音色，跨家族必须重新复刻。"""
    m = str(model or "").strip().lower()
    if m.startswith("qwen"):
        return "qwen"
    if m.startswith("cosyvoice"):
        return "cosyvoice"
    return m


def _bailian_cli_paths() -> tuple[Path, Path]:
    root = Path(__file__).resolve().parents[3]
    node = root / "runtime" / "node" / "node.exe"
    mjs = root / "skills" / "bailian" / "bailian-cli" / "node_modules" / "bailian-cli" / "dist" / "bailian.mjs"
    return node, mjs


def _bl_speech(args: list[str], *, timeout: int = 600) -> str:
    """调用捆绑的百炼 CLI `bl speech ...`（用设置里的按量付费 Key，屏蔽 token-plan base_url）。"""
    import subprocess

    node, mjs = _bailian_cli_paths()
    if not node.is_file() or not mjs.is_file():
        raise RuntimeError("未找到捆绑的百炼 CLI（bailian-cli）")
    key = dashscope_key()
    if not key:
        raise RuntimeError("未配置百炼 API Key（DASHSCOPE_PAYG_API_KEY）")
    env = dict(os.environ)
    env["DASHSCOPE_API_KEY"] = key
    env.pop("DASHSCOPE_BASE_URL", None)
    r = subprocess.run([str(node), str(mjs), "speech", *args, "--output", "json"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("百炼 CLI 调用失败：" + ((r.stderr or r.stdout or "")[-300:]))
    return r.stdout or ""


def enroll_voice_qwen(audio_path: Path, model: str = "qwen-audio-3.1-tts-plus") -> str:
    """Qwen-Audio-TTS 声音复刻（返回绑定该模型的 voice_id）。"""
    import uuid as _uuid

    prefix = "ts" + _uuid.uuid4().hex[:6]
    out = _bl_speech(["voice", "clone", "--audio", str(audio_path), "--prefix", prefix, "--target-model", model], timeout=300)
    data = json.loads(out)
    vid = ((data.get("output") or {}).get("voice_id")) or ""
    if not vid:
        raise RuntimeError("声音复刻未返回 voice_id：" + out[:200])
    return str(vid)


def download_voice_ref(voice_id: str, out_path: Path, timeout: int = 120) -> Path:
    """从百炼取回克隆音色的参考音频（voice preview），下载到 out_path。返回文件路径。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out = _bl_speech(["voice", "preview", "--id", str(voice_id), "--out", str(out_path)], timeout=timeout)
    if out_path.is_file() and out_path.stat().st_size > 1000:
        return out_path
    # 有些版本只返回 resource_link 不落盘 → 自己下载
    try:
        data = json.loads(out)
    except Exception:  # noqa: BLE001
        data = {}
    url = str(data.get("resource_link") or (data.get("output") or {}).get("resource_link") or "").strip()
    if not url:
        raise RuntimeError("百炼未返回该音色的参考音频（" + (out or "")[:180] + "）")
    req = urllib.request.Request(url, headers={"User-Agent": "talk_studio"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out_path.write_bytes(r.read())
    if not out_path.is_file() or out_path.stat().st_size < 1000:
        raise RuntimeError("参考音频下载失败")
    return out_path


# ---- Qwen-Audio-TTS 合成策略（0.16.0 重做）
# 旧做法：按空行 + 每个【】标记把文案切成 5~15 个字的小段，每段单独调一次 CLI 合成，
# 每段裁首尾静音、段间插 450ms 纯静音 → 每小段都从零开始起调（句尾降调被截断、句间无连贯），
# 元音/停顿机械一致，听感"一字一句蹦出来"。实测 283 字文案被切成 10 次调用（其中一段以「。」开头）。
# 现做法：**整段一次合成**（模型自己的韵律、停顿、语气连续），只有超过安全长度才按句子边界切成
# 最少的几大段；不再裁静音（单段时），不再插数字静音。
# Qwen-Audio-TTS 也不支持【笑】【停顿】等标记与 SSML（实测 <break> 会被念成 "break time 800ms"），
# 标记在这里统一剥掉，只留正文与标点；语气通过 --instruction，语速通过 --rate。
_QWEN_MARKER_RE = None
_QWEN_CHUNK_CHARS = 800     # 单次合成安全长度（实测 720 字单次正常）；超过才按句末标点切
_QWEN_CHUNK_GAP_MS = 200    # 多段拼接时唯一需要的接缝静音（整段合成时不用）


def qwen_plain_text(text: str) -> str:
    """Qwen TTS 的朗读文本：剥掉【】语气标记，保留正文标点；多段直接连成一段（不加静音）。"""
    import re

    global _QWEN_MARKER_RE
    if _QWEN_MARKER_RE is None:
        _QWEN_MARKER_RE = re.compile(r"【\s*/?\s*(?:笑|叹气|停顿|停|轻声|重音|强调|快|慢)\s*(?:\d+)?\s*】")
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"^\s*[#>*\-]+\s+", "", t, flags=re.M)
    t = t.replace("**", "").replace("`", "")
    t = _QWEN_MARKER_RE.sub("", t)
    paras = [re.sub(r"[ \t]+", " ", p).strip() for p in re.split(r"\n+", t) if p.strip()]
    out = ""
    for p in paras:
        if out and out[-1].isascii() and out[-1].isalnum() and p[:1].isascii() and p[:1].isalnum():
            out += " " + p
        else:
            out += p
    return out.strip()


def _split_qwen_chunks(text: str, limit: int = _QWEN_CHUNK_CHARS) -> list[str]:
    """超过安全长度才切：优先在句末标点处切，打包成尽量少的大段。"""
    import re

    if len(text) <= limit:
        return [text]
    sents = [s for s in re.split(r"(?<=[。！？!?…])", text) if s.strip()]
    chunks: list[str] = []
    buf = ""
    for s in sents:
        if buf and len(buf) + len(s) > limit:
            chunks.append(buf)
            buf = s
        else:
            buf += s
    if buf:
        chunks.append(buf)
    out: list[str] = []
    for c in chunks:
        while len(c) > limit:
            out.append(c[:limit])
            c = c[limit:]
        if c:
            out.append(c)
    return out


def qwen_tts(*, voice_id: str, text: str, out_path: Path, model: str = "qwen-audio-3.1-tts-plus",
             speech_rate: float = 1.0, instruction: str = "", pause_ms: int = 0) -> float:
    """Qwen-Audio-TTS 合成：整段一次调用（不拆句、不裁静音），写出 24k mono 16bit WAV。

    - instruction：透传 --instruction（语气），空 = 原声不加指令
    - speech_rate：透传 --rate（0.5~2.0）
    - pause_ms：保留参数签名；整段合成不需要人工插静音（模型的标点停顿是自然韵律）
    """
    import re
    import tempfile

    flat = qwen_plain_text(text)
    if not re.search(r"[0-9A-Za-z\u4e00-\u9fff]", flat):
        raise RuntimeError("文案为空（去掉语气标记后没有可朗读的文字）")
    chunks = _split_qwen_chunks(flat)
    rate = max(0.5, min(2.0, float(speech_rate or 1.0)))
    instr = str(instruction or "").strip()[:300]

    params: tuple[int, int, int] | None = None
    parts: list[bytes] = []
    with tempfile.TemporaryDirectory() as td:
        for n, chunk in enumerate(chunks, 1):
            outp = Path(td) / f"q{n}.wav"
            args = ["synthesize", "--text", chunk, "--model", model, "--voice", voice_id,
                    "--format", "wav", "--out", str(outp)]
            if instr:
                args += ["--instruction", instr]
            if abs(rate - 1.0) > 0.01:
                args += ["--rate", f"{rate:.2f}"]
            _bl_speech(args, timeout=900)
            with wave.open(str(outp), "rb") as w:
                if params is None:
                    params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
                fr_ = w.readframes(w.getnframes())
            if len(chunks) > 1:
                fr_ = _trim_silence(fr_, params)  # 只有多段拼接时才裁接缝静音
            parts.append(fr_)

    assert params is not None
    nch, sw, fr = params
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(nch)
        w.setsampwidth(sw)
        w.setframerate(fr)
        for i, pcm in enumerate(parts):
            if i > 0:
                w.writeframes(b"\x00" * int(fr * nch * sw * (_QWEN_CHUNK_GAP_MS / 1000.0)))
            w.writeframes(pcm)
    return wav_duration(out_path)


def synth_tts(*, model: str, voice_id: str, text: str, out_path: Path, speech_rate: float = 1.0,
              instruction: str = "", pause_ms: int = 0) -> float:
    """按模型名分发：qwen-audio-* → Qwen TTS CLI；其余 → CosyVoice。"""
    if is_qwen_tts(model):
        return qwen_tts(voice_id=voice_id, text=text, out_path=out_path, model=model,
                        speech_rate=speech_rate, instruction=instruction, pause_ms=pause_ms)
    return cosyvoice_tts(voice_id=voice_id, text=text, out_path=out_path, model=model,
                         speech_rate=speech_rate, instruction=instruction, pause_ms=pause_ms)


def wav_duration(path: Path) -> float:
    try:
        with wave.open(str(path), "rb") as w:
            dur = w.getnframes() / float(w.getframerate() or 1)
            if 0 < dur < 36000:
                return round(dur, 3)
        # 头部占位：按实际数据量估算（16bit mono）
        size = path.stat().st_size
        return round(max(0.0, (size - 44) / 48000.0), 3)
    except Exception:
        size = path.stat().st_size if path.exists() else 0
        return round(max(0.0, (size - 44) / 48000.0), 3)


# ---------------------------------------------------------------- RunningHub AI 应用（数字人视频）

RH_HOST = "https://www.runninghub.cn"
RH_API = RH_HOST + "/openapi/v2"
DEFAULT_RH_APP_ID = "2132020791385616385"


def rh_key() -> str:
    return (
        os.environ.get("RH_API_KEY")
        or os.environ.get("RUNNINGHUB_API_KEY")
        or _settings_key("integration_keys", "runninghub")
        or ""
    ).strip()


def _rh_http(url, *, payload=None, params=None, timeout=120, method=None, data=None, headers=None):
    hdrs = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    elif data is not None:
        body = data
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=body, headers=hdrs, method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"RunningHub 接口错误 HTTP {exc.code}: {exc.read().decode('utf-8', 'replace')[:200]}") from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"RunningHub 请求失败：{str(exc)[:200]}") from exc


def rh_account() -> dict[str, Any]:
    key = rh_key()
    if not key:
        return {"ok": False, "message": "未配置 RunningHub API Key"}
    try:
        d = _rh_http(RH_HOST + "/uc/openapi/accountStatus", payload={"apikey": key}, timeout=20)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)[:200]}
    if d.get("code") != 0:
        return {"ok": False, "message": str(d.get("msg") or "Key 校验失败")[:200]}
    data = d.get("data") or {}
    return {
        "ok": True,
        "balance": str(data.get("remainMoney", "0")),
        "coins": str(data.get("remainCoins", "0")),
        "currency": data.get("currency", "CNY"),
        "running": str(data.get("currentTaskCounts", "0")),
    }


def rh_app_upload(path: Path) -> str:
    key = rh_key()
    boundary = "----ts" + uuid.uuid4().hex
    content = path.read_bytes()
    parts: list[bytes] = []
    for k, v in (("apiKey", key), ("fileType", "input")):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    d = _rh_http(
        RH_HOST + "/task/openapi/upload",
        data=b"".join(parts),
        timeout=300,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    if d.get("code") != 0:
        raise RuntimeError("RunningHub 上传失败：" + json.dumps(d, ensure_ascii=False)[:200])
    name = (d.get("data") or {}).get("fileName")
    if not name:
        raise RuntimeError("RunningHub 上传未返回 fileName")
    return str(name)


def rh_app_nodes(webapp_id: str) -> list[dict[str, Any]]:
    key = rh_key()
    d = _rh_http(RH_HOST + "/api/webapp/apiCallDemo", params={"apiKey": key, "webappId": str(webapp_id)}, timeout=60)
    nodes = (d.get("data") or {}).get("nodeInfoList") or []
    if not nodes:
        raise RuntimeError("该 RunningHub 应用没有可调用节点：" + json.dumps(d, ensure_ascii=False)[:200])
    return list(nodes)


# 素材加载节点「空槽」的写法（与 RunningHub apiCallDemo 的默认空值一致：图=""，视频/音频="None"）
_MEDIA_SLOT_EMPTY = {"LoadImage": "", "LoadVideo": "None", "LoadAudio": "None"}


def rh_app_submit(webapp_id: str, overrides: dict[str, dict[str, str]]) -> str:
    """overrides: {nodeId: {fieldName: value}}；value 以 @file: 开头表示先上传本地文件。

    v0.30.5：webapp 的 apiCallDemo 节点表里 LoadImage/LoadVideo/LoadAudio 带着作者 demo 留下的示例素材
    （LoadImage 图01..图10 十张 openapi/... 示例图）——没被 overrides 覆盖的素材槽一律清空，
    只把本次真正要传的参考图 / 音频（@file）发给模型。
    """
    key = rh_key()
    if not key:
        raise RuntimeError("未配置 RunningHub API Key（Desktop 设置 → AIGC 平台 → RunningHub）")
    nodes = rh_app_nodes(webapp_id)
    for n in nodes:
        nid = str(n.get("nodeId"))
        fn = str(n.get("fieldName"))
        ov = (overrides.get(nid) or {}).get(fn)
        if ov is None:
            nm = str(n.get("nodeName") or "")
            if nm in _MEDIA_SLOT_EMPTY:
                n["fieldValue"] = _MEDIA_SLOT_EMPTY[nm]
            continue
        if isinstance(ov, str) and ov.startswith("@file:"):
            ov = rh_app_upload(Path(ov[6:]))
        n["fieldValue"] = str(ov)
    payload = {"apiKey": key, "webappId": int(webapp_id), "nodeInfoList": nodes}
    d = _rh_http(RH_HOST + "/task/openapi/ai-app/run", payload=payload, timeout=120)
    if d.get("code") != 0:
        raise RuntimeError("RunningHub 提交失败：" + str(d.get("msg") or json.dumps(d, ensure_ascii=False)[:200]))
    task_id = (d.get("data") or {}).get("taskId")
    if not task_id:
        raise RuntimeError("RunningHub 未返回 taskId")
    return str(task_id)


def rh_query(task_id: str) -> dict[str, Any]:
    key = rh_key()
    return _rh_http(
        RH_HOST + "/openapi/v2/query",
        payload={"taskId": str(task_id)},
        timeout=30,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
    )


def rh_result_url(q: dict[str, Any]) -> str:
    for it in q.get("results") or []:
        u = it.get("url") or it.get("outputUrl")
        if u:
            return str(u)
    return ""


def rh_download(url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=600) as r:
        dest.write_bytes(r.read())
    return dest


# ---------------------------------------------------------------- 参考视频文案提取（抖音链接 / 上传视频 → 百炼 ASR）

import re as _re
import subprocess as _sp

ASR_MODEL = "qwen3-asr-flash"
_MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
_URL_RE = _re.compile(r"https?://[^\s\"'<>，。]+")


def ffmpeg_to_audio(src: Path, dst_mp3: Path) -> Path:
    """任意视频/音频 -> 16k 单声道 32k mp3（ASR 输入）。"""
    dst_mp3.parent.mkdir(parents=True, exist_ok=True)
    r = _sp.run(
        ["ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(dst_mp3)],
        capture_output=True, text=True, timeout=900,
    )
    if r.returncode != 0 or not dst_mp3.is_file() or dst_mp3.stat().st_size < 1024:
        raise RuntimeError("音频抽取失败（ffmpeg）：" + (r.stderr or "")[-200:])
    return dst_mp3


def _get_follow(url: str, *, timeout: int = 30):
    import httpx

    with httpx.Client(follow_redirects=True, timeout=timeout, headers={"User-Agent": _MOBILE_UA}) as c:
        return c.get(url)


def resolve_douyin(share_text: str) -> dict[str, Any]:
    """从抖音分享文案/链接解析视频信息：{aweme_id, desc, author, tags, video_url}。"""
    m = _URL_RE.search(share_text or "")
    if not m:
        raise RuntimeError("没有找到链接：请粘贴抖音分享文案或完整链接")
    r = _get_follow(m.group(0))
    final = str(r.url)
    mm = _re.search(r"/(?:video|note)/(\d{10,25})", final) or _re.search(
        r"(?:modal_id|aweme_id|vid)=(\d{10,25})", final
    )
    aweme_id = mm.group(1) if mm else ""
    if not aweme_id:
        raise RuntimeError("未能从链接解析出视频 ID（链接可能失效或不是抖音视频）")
    page = _get_follow(f"https://www.iesdouyin.com/share/video/{aweme_id}/")
    mm2 = _re.search(r"_ROUTER_DATA\s*=\s*(\{.*?\})</script>", page.text, _re.S)
    if not mm2:
        raise RuntimeError("抖音页面结构变化，未能读取视频信息")
    data = json.loads(mm2.group(1))
    items: list[Any] = []
    for _k, v in (data.get("loaderData") or {}).items():
        if isinstance(v, dict) and isinstance(v.get("videoInfoRes"), dict):
            items = v["videoInfoRes"].get("item_list") or []
            break
    if not items:
        raise RuntimeError("未取到视频（可能已删除/私密/需要登录）")
    it = items[0]
    video = it.get("video") or {}
    urls = ((video.get("play_addr") or {}).get("url_list")) or []
    video_url = ""
    for u in urls:
        if u:
            video_url = str(u).replace("playwm", "play")
            break
    if not video_url:
        raise RuntimeError("未取到视频播放地址")
    tags = [str(t.get("hashtag_name")) for t in (it.get("text_extra") or []) if t.get("hashtag_name")]
    return {
        "aweme_id": aweme_id,
        "desc": str(it.get("desc") or ""),
        "author": str(((it.get("author") or {}).get("nickname")) or ""),
        "tags": tags,
        "video_url": video_url,
    }


def download_video(url: str, dest: Path) -> Path:
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": _MOBILE_UA, "Referer": "https://www.douyin.com/"}
    with httpx.Client(follow_redirects=True, timeout=300, headers=headers) as c:
        with c.stream("GET", url) as r:
            r.raise_for_status()
            with open(dest, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
    if not dest.is_file() or dest.stat().st_size < 10240:
        raise RuntimeError("视频下载失败（文件过小）")
    return dest


def asr_transcribe(audio_path: Path, *, timeout: int = 300) -> str:
    """百炼 qwen3-asr-flash：音频 -> 文本（支持 mp3/wav）。"""
    key = dashscope_key()
    if not key:
        raise RuntimeError("未配置百炼 API Key（DASHSCOPE_PAYG_API_KEY）")
    raw = audio_path.read_bytes()
    if len(raw) > 8 * 1024 * 1024:
        raise RuntimeError("音频超过 8MB，请裁剪后再试")
    mime = "audio/mpeg" if audio_path.suffix.lower() == ".mp3" else "audio/wav"
    data_uri = f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")
    payload = {
        "model": ASR_MODEL,
        "input": {"messages": [{"role": "user", "content": [{"audio": data_uri}]}]},
        "parameters": {"asr_options": {"language": "zh", "enable_itn": True}},
    }
    req = urllib.request.Request(
        DASHSCOPE_BASE + "/services/aigc/multimodal-generation/generation",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError("语音转写失败：" + exc.read().decode("utf-8", "replace")[:200]) from exc
    text = ""
    try:
        content = data["output"]["choices"][0]["message"]["content"]
        text = "".join(str(c.get("text") or "") for c in content if isinstance(c, dict)).strip()
    except Exception:  # noqa: BLE001
        text = ""
    if not text:
        raise RuntimeError("语音转写没有返回文本：" + json.dumps(data, ensure_ascii=False)[:200])
    return text


# ---------------------------------------------------------------- 成片剪辑：自动字幕 + 样式烧制

def clean_copy_for_tts(text: str) -> str:
    """去掉语气标记与 markdown 符号后的纯文本（字幕/标题用）。"""
    import re as _re

    t = str(text or "")
    t = _re.sub(r"【[^】]{0,12}】", "", t)
    t = _re.sub(r"^\s*[#>*\-]+\s+", "", t, flags=_re.M)
    return t.replace("**", "").replace("`", "").strip()


def split_subtitle_lines(text: str, max_chars: int = 14) -> list[str]:
    """把文案切成适合做字幕的短句：按句号/问号/感叹号/分号切，长句再按逗号切。"""
    import re as _re

    t = clean_copy_for_tts(text)
    t = _re.sub(r"[ \t]+", " ", t)
    out: list[str] = []
    for para in _re.split(r"\n+", t):
        para = para.strip()
        if not para:
            continue
        for sent in _re.split(r"(?<=[。！？!?；;])", para):
            sent = sent.strip()
            if not sent:
                continue
            if len(sent) <= max_chars:
                out.append(sent)
                continue
            parts = [s for s in _re.split(r"(?<=[，,、：:])", sent) if s.strip()]
            buf = ""
            for part in parts:
                if buf and len(buf) + len(part) > max_chars:
                    out.append(buf.strip())
                    buf = part
                else:
                    buf += part
            if buf.strip():
                out.append(buf.strip())
    return out


def _norm_chars(s: str) -> str:
    import re as _re

    return _re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", s or "").lower()


def _whisper_word_times(audio_path: Path) -> list[tuple[str, float, float]]:
    """用 faster-whisper 取逐词时间戳；不可用时返回空列表。"""
    import subprocess as _sp
    import tempfile

    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        return []
    tmp = Path(tempfile.gettempdir()) / f"ts_sub_{int(time.time() * 1000)}.wav"
    try:
        r = _sp.run(["ffmpeg", "-y", "-i", str(audio_path), "-ac", "1", "-ar", "16000", str(tmp)],
                    capture_output=True, timeout=300)
        if r.returncode != 0 or not tmp.is_file():
            return []
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segs, _info = model.transcribe(str(tmp), language="zh", word_timestamps=True, vad_filter=False)
        words: list[tuple[str, float, float]] = []
        for seg in segs:
            for w in (getattr(seg, "words", None) or []):
                txt = (w.word or "").strip()
                if txt:
                    words.append((txt, float(w.start), float(w.end)))
        return words
    except Exception:  # noqa: BLE001
        return []
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:  # noqa: BLE001
            pass


def align_subtitles(text: str, audio_path: Path, duration: float, *, max_chars: int = 14) -> list[dict[str, Any]]:
    """把文案切成字幕条并对齐到音频时间：{start, end, text}。"""
    import difflib

    lines = split_subtitle_lines(text, max_chars=max_chars)
    if not lines:
        return []
    total = float(duration or 0.0)
    joined = "".join(_norm_chars(x) for x in lines)
    if not joined or total <= 0:
        return [{"start": 0.0, "end": round(total, 2), "text": x} for x in lines]
    # 每条字幕在 joined 中的字符区间
    spans: list[tuple[int, int]] = []
    pos = 0
    for x in lines:
        n = len(_norm_chars(x))
        spans.append((pos, pos + max(1, n)))
        pos += max(1, n)
    char_times: list[float | None] = [None] * len(joined)
    words = _whisper_word_times(audio_path)
    if words:
        wchars: list[str] = []
        wtimes: list[float] = []
        for wtxt, ws, we in words:
            ncs = _norm_chars(wtxt)
            if not ncs:
                continue
            for k, ch in enumerate(ncs):
                wchars.append(ch)
                wtimes.append(ws + (we - ws) * (k + 0.5) / len(ncs))
        sm = difflib.SequenceMatcher(None, "".join(wchars), joined, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag in ("equal", "replace") and (i2 - i1) > 0:
                for k in range(j2 - j1):
                    wi = i1 + min(k, i2 - i1 - 1)
                    if wi < len(wtimes):
                        char_times[j1 + k] = wtimes[wi]
    # 填充缺失时间：按比例估计
    def fallback(idx: int) -> float:
        return round(total * idx / max(1, len(joined)), 2)

    last = 0.0
    for i in range(len(char_times)):
        if char_times[i] is None:
            char_times[i] = None
    known = [i for i, v in enumerate(char_times) if v is not None]
    for i in range(len(char_times)):
        if char_times[i] is None:
            prev_i = max([k for k in known if k < i], default=None)
            next_i = min([k for k in known if k > i], default=None)
            if prev_i is not None and next_i is not None and next_i != prev_i:
                a, b = char_times[prev_i], char_times[next_i]
                char_times[i] = a + (b - a) * (i - prev_i) / (next_i - prev_i)
            elif prev_i is not None:
                char_times[i] = min(total, char_times[prev_i] + 0.08)
            elif next_i is not None:
                char_times[i] = max(0.0, char_times[next_i] - 0.08)
            else:
                char_times[i] = fallback(i)
    subs: list[dict[str, Any]] = []
    for (a, b), line in zip(spans, lines):
        a = min(a, len(char_times) - 1)
        b = min(max(b, a + 1), len(char_times))
        st = float(char_times[a] or 0.0)
        en = float(char_times[min(b - 1, len(char_times) - 1)] or st) + 0.15
        st = max(st, last)
        en = min(max(en, st + 0.4), total)
        if en <= st:
            en = min(total, st + 0.6)
        last = en - 0.02
        subs.append({"start": round(st, 2), "end": round(en, 2), "text": line})
    return subs


def _srt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms >= 1000:
        s += 1
        ms -= 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(subs: list[dict[str, Any]]) -> str:
    out = []
    for i, s in enumerate(subs, 1):
        out.append(f"{i}\n{_srt_ts(s['start'])} --> {_srt_ts(s['end'])}\n{s['text']}\n")
    return "\n".join(out)


def _ass_color(hex_color: str, default: str = "#FFFFFF") -> str:
    import re as _re

    h = str(hex_color or "").strip().lstrip("#")
    if not _re.fullmatch(r"[0-9a-fA-F]{6}", h or ""):
        h = default.lstrip("#")
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ass_escape(s: str) -> str:
    return (s or "").replace("\\", "\\\\").replace("{", "｛").replace("}", "｝").replace("\n", "\\N")


def build_ass(
    subs: list[dict[str, Any]],
    *,
    width: int,
    height: int,
    duration: float,
    font: str = "Microsoft YaHei",
    sub_enabled: bool = True,
    sub_size: int = 72,
    sub_color: str = "#FFFFFF",
    sub_outline_color: str = "#000000",
    sub_outline_w: float = 3.0,
    sub_x: float = 50.0,
    sub_y: float = 70.0,
    title_enabled: bool = False,
    title_text: str = "",
    title_size: int = 92,
    title_color: str = "#FFE14D",
    title_outline_color: str = "#000000",
    title_outline_w: float = 3.0,
    title_x: float = 50.0,
    title_y: float = 16.0,
) -> str:
    """生成 ASS：字幕与标题各一个 Style（按百分比定位用 \\pos）。"""
    c_sub, o_sub = _ass_color(sub_color), _ass_color(sub_outline_color)
    c_ttl, o_ttl = _ass_color(title_color), _ass_color(title_outline_color)

    # 自适应：标题过长自动缩小字号并最多折两行；字幕按最长一条自动收字号，避免出画
    def _vis_len(s: str) -> float:
        return sum(0.55 if ord(ch) < 128 else 1.0 for ch in str(s or ""))

    title_lines: list[str] = []
    tt = str(title_text or "").strip()
    if title_enabled and tt:
        units = sum(0.55 if ord(ch) < 128 else 1.0 for ch in tt)
        max_units = max(4.0, width * 0.92 / max(1, int(title_size)))
        if units > max_units:
            n_lines = 2 if units <= max_units * 1.8 else 3
            title_size = max(24, int(title_size * max_units * n_lines / units))
            per_line = units / n_lines
            # 优先在标点处折行（两行时），否则按字数均分
            punct = "，。：；、！？,.:;!? "
            best, best_diff = -1, 1e9
            if n_lines == 2:
                acc0 = 0.0
                for idx, ch in enumerate(tt[:-1]):
                    acc0 += 0.55 if ord(ch) < 128 else 1.0
                    if ch in punct and abs(acc0 - per_line) < best_diff:
                        best, best_diff = idx + 1, abs(acc0 - per_line)
            if best > 0:
                title_lines = [tt[:best], tt[best:].lstrip()]
            else:
                pass
            cur, acc = "", 0.0
            for ch in ([] if best > 0 else tt):
                w_ch = 0.55 if ord(ch) < 128 else 1.0
                if acc + w_ch > per_line + 0.01 and cur and len(title_lines) < n_lines - 1:
                    title_lines.append(cur)
                    cur, acc = "", 0.0
                cur += ch
                acc += w_ch
            if cur and best <= 0:
                title_lines.append(cur)
        else:
            title_lines = [tt]
    if sub_enabled and subs:
        longest = max((_vis_len(it.get("text", "")) for it in subs), default=0.0)
        limit = max(1.0, width * 0.92 / max(1, int(sub_size)))
        if longest > limit:
            sub_size = max(20, int(sub_size * limit / longest))
    head = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {int(width)}",
        f"PlayResY: {int(height)}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{font},{int(sub_size)},{c_sub},{c_sub},{o_sub},&H00000000,1,0,0,0,100,100,0,0,1,{sub_outline_w},0,5,10,10,10,1",
        f"Style: Title,{font},{int(title_size)},{c_ttl},{c_ttl},{o_ttl},&H00000000,1,0,0,0,100,100,0,0,1,{title_outline_w},0,5,10,10,10,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    def ts(x: float) -> str:
        x = max(0.0, x)
        h = int(x // 3600); m = int((x % 3600) // 60); s = x % 60
        return f"{h}:{m:02d}:{s:05.2f}"

    events: list[str] = []
    if title_enabled and str(title_text or "").strip():
        tx = int(round(width * max(0.0, min(100.0, float(title_x))) / 100.0))
        ty = int(round(height * max(0.0, min(100.0, float(title_y))) / 100.0))
        t_esc = "\\N".join(_ass_escape(x) for x in title_lines)
        events.append(f"Dialogue: 1,{ts(0)},{ts(max(0.5, duration))},Title,,0,0,0,,{{\\pos({tx},{ty})}}{t_esc}")
    if sub_enabled:
        sx = int(round(width * max(0.0, min(100.0, float(sub_x))) / 100.0))
        sy = int(round(height * max(0.0, min(100.0, float(sub_y))) / 100.0))
        for i, it in enumerate(subs):
            t0 = float(it["start"]); t1 = float(it["end"])
            if i + 1 < len(subs):
                t1 = min(t1, float(subs[i + 1]["start"]) + 0.05) if float(subs[i + 1]["start"]) > t0 + 0.1 else t1
            if t1 <= t0:
                t1 = t0 + 0.4
            events.append(f"Dialogue: 0,{ts(t0)},{ts(t1)},Sub,,0,0,0,,{{\\pos({sx},{sy})}}{_ass_escape(it['text'])}")
    return "\n".join(head + events) + "\n"


def burn_ass(video_in: Path, ass_path: Path, video_out: Path, *, crf: int = 18) -> Path:
    """用 libass 把 ASS 烧进视频（在 ass 所在目录执行，避免 Windows 路径转义问题）。"""
    import subprocess as _sp

    work = ass_path.parent
    video_out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-i", str(video_in.resolve()),
        "-vf", f"ass={ass_path.name}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart",
        str(video_out.resolve()),
    ]
    r = _sp.run(cmd, cwd=str(work), capture_output=True, text=True, timeout=1800)
    if r.returncode != 0 or not video_out.is_file() or video_out.stat().st_size < 1024:
        raise RuntimeError("字幕烧制失败：" + (r.stderr or "")[-300:])
    return video_out


def video_meta(path: Path) -> dict[str, Any]:
    """ffprobe 取宽高/时长。"""
    import subprocess as _sp

    try:
        r = _sp.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=width,height:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30,
        )
        d = json.loads(r.stdout or "{}")
        st = (d.get("streams") or [{}])[0]
        return {"width": int(st.get("width") or 0), "height": int(st.get("height") or 0),
                "duration": float((d.get("format") or {}).get("duration") or 0.0)}
    except Exception:  # noqa: BLE001
        return {"width": 0, "height": 0, "duration": 0.0}


def concat_videos(paths: list[Path], out_path: Path) -> Path:
    """把多段同源生成的数字人视频顺序拼成一条成片（先 stream copy，失败则重编码）。"""
    import subprocess as _sp

    path_list = [p for p in paths if p.is_file()]
    if not path_list:
        raise RuntimeError("没有可拼接的分段视频")
    if len(path_list) == 1:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if path_list[0].resolve() != out_path.resolve():
            import shutil as _sh
            _sh.copyfile(path_list[0], out_path)
        return out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    lst = out_path.with_suffix(".txt")
    lines = []
    for p in path_list:
        s = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{s}'")
    lst.write_text("\n".join(lines), encoding="utf-8")

    def _run(cmd: list[str]) -> bool:
        r = _sp.run(cmd, capture_output=True, text=True, timeout=1800)
        return r.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 1024

    if _run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out_path)]):
        return out_path
    ok = _run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out_path),
    ])
    if not ok:
        raise RuntimeError("分段视频拼接失败（ffmpeg）")
    return out_path


def _pcm16k(path: Path):
    """解码成 16k 单声道 float32（numpy）。"""
    import subprocess as _sp
    import numpy as _np
    r = _sp.run(["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                capture_output=True, timeout=600)
    return _np.frombuffer(r.stdout, dtype=_np.int16).astype(_np.float32) / 32768.0


def plan_chunks(audio_path: Path, chunk_sec: float = 15.0, min_dur: float = 6.0, max_dur: float = 20.0) -> list[tuple[float, float]]:
    """把音频切成多段 (offset, dur)。切点优先落在停顿（静音段）中间，避免把词/句子拦腰切断；
    RunningHub 数字人应用单次生成 <= 15 秒左右（太长会 OOM），所以每段控制在 min_dur~max_dur。"""
    import numpy as _np
    SR = 16000
    A = _pcm16k(audio_path)
    total = len(A) / SR
    if total <= 0:
        return [(0.0, 0.0)]
    if total <= max_dur:
        return [(0.0, round(total, 2))]
    hop = int(0.02 * SR)
    n = len(A) // hop
    env = _np.sqrt(_np.mean((A[:n * hop].reshape(n, hop)) ** 2, axis=1))
    thr = max(0.006, float(_np.percentile(env, 20)) * 0.5)
    quiet = env < thr
    # 静音段（>=0.22s）的中点作为候选切点
    cands: list[float] = []
    i = 0
    while i < n:
        if quiet[i]:
            j = i
            while j < n and quiet[j]:
                j += 1
            if (j - i) * 0.02 >= 0.22:
                cands.append((i + j) / 2.0 * 0.02)
            i = j
        else:
            i += 1
    cuts: list[float] = []
    pos = 0.0
    while total - pos > max_dur:
        lo, hi = pos + min_dur, min(pos + max_dur, total - min_dur)
        target = pos + chunk_sec
        window = [c for c in cands if lo <= c <= hi]
        if window:
            cut = min(window, key=lambda c: abs(c - target))
        else:
            cut = min(target, hi)
        if cut <= pos + 1.0:
            cut = min(pos + chunk_sec, hi)
        cuts.append(round(cut, 2))
        pos = cut
    segs: list[tuple[float, float]] = []
    prev = 0.0
    for c in cuts:
        segs.append((round(prev, 2), round(c - prev, 2)))
        prev = c
    segs.append((round(prev, 2), round(total - prev, 2)))
    return segs


def assemble_chunks(chunks: list[Path], durs: list[float], audio_path: Path, out_path: Path) -> Path:
    """把各分段视频拼成一条成片，并保证与原始配音严格对齐。

    每段生成的视频比请求时长多出约 0.06s 尾巴、音频为 AAC（带编码延迟），直接 concat 会让
    每段多出 ~0.1s 音画漂移（段数越多越明显）。这里：每段视频裁到精确 dur（去掉尾巴）→ 拼成
    纯视频轨 → 用**原始连续配音**做音轨 → 声音与口型零漂移，句间停顿原样保留。
    """
    import subprocess as _sp
    work = out_path.parent / (out_path.stem + "_asm")
    work.mkdir(parents=True, exist_ok=True)
    trimmed: list[Path] = []
    for idx, (p, d) in enumerate(zip(chunks, durs)):
        tp = work / f"v{idx:02d}.mp4"
        cmd = ["ffmpeg", "-y", "-i", str(p), "-t", f"{float(d):.3f}", "-an",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", str(tp)]
        r = _sp.run(cmd, capture_output=True, text=True, timeout=1800)
        if r.returncode != 0 or not tp.is_file() or tp.stat().st_size < 1024:
            raise RuntimeError("分段裁剪失败：" + (r.stderr or "")[-200:])
        trimmed.append(tp)
    lst = work / "list.txt"
    lst.write_text("\n".join("file '%s'" % str(p.resolve()).replace("\\", "/") for p in trimmed), encoding="utf-8")
    silent = work / "video.mp4"
    r = _sp.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(silent)],
                capture_output=True, text=True, timeout=1800)
    if r.returncode != 0 or not silent.is_file():
        raise RuntimeError("分段拼接失败：" + (r.stderr or "")[-200:])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    r = _sp.run(["ffmpeg", "-y", "-i", str(silent), "-i", str(audio_path),
                 "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                 "-shortest", "-movflags", "+faststart", str(out_path)],
                capture_output=True, text=True, timeout=1800)
    if r.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
        raise RuntimeError("音轨合成失败：" + (r.stderr or "")[-200:])
    # 中间产物（裁齐的分段 + 纯视频轨 + list.txt）用完即删，不再留 {out}_asm 目录
    import shutil as _shutil
    _shutil.rmtree(work, ignore_errors=True)
    return out_path
