"""talk_studio 时间轴引擎（本地 ffmpeg）：

- 静音检测 / 死气口收紧（按句间停顿阈值裁剪）
- 配图空镜排期（按句子边界自动落点，0.4s 叠化）
- 逐句字幕 + 片头标题 + 收尾大字 ASS 合成
- 叠化合成 + BGM 混音（淡入淡出）+ 输出成片

全部为纯函数，不访问数据库；由 actions.auto_edit 编排调用。
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any

SR = 16000


# ---------------------------------------------------------------- ffmpeg 基础

def _run(cmd: list[str], *, cwd: str | None = None, timeout: int = 3600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def probe_video(path: str | Path) -> dict[str, Any]:
    r = _run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
              "-of", "json", str(path)], timeout=120)
    try:
        d = json.loads(r.stdout or "{}")
    except Exception:  # noqa: BLE001
        d = {}
    out = {"duration": 0.0, "width": 0, "height": 0}
    try:
        out["duration"] = float((d.get("format") or {}).get("duration") or 0)
    except Exception:  # noqa: BLE001
        pass
    for s in d.get("streams") or []:
        if s.get("codec_type") == "video":
            out["width"] = int(s.get("width") or 0)
            out["height"] = int(s.get("height") or 0)
            break
    return out


def read_pcm16k(audio_or_video: str | Path) -> list[float]:
    """用 ffmpeg 解出 16k 单声道 PCM，返回归一化采样（float list）。"""
    import numpy as np

    cmd = ["ffmpeg", "-v", "error", "-i", str(audio_or_video), "-vn", "-ac", "1", "-ar", str(SR), "-f", "s16le", "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("音频解码失败：" + (r.stderr or b"")[-200:].decode("utf-8", "replace"))
    x = np.frombuffer(r.stdout, dtype=np.int16).astype("float32") / 32768.0
    return x


# ---------------------------------------------------------------- 静音 / 死气口

def detect_gaps(x, duration: float | None = None, thr: float = 0.006, win: float = 0.02, min_len: float = 0.25) -> list[tuple[float, float]]:
    """返回连续静音区间 [(start, end), ...]（秒）。"""
    import numpy as np

    n = len(x)
    step = max(1, int(win * SR))
    wins = n // step
    if wins <= 0:
        return []
    arr = x[: wins * step].reshape(wins, step)
    rms = np.sqrt((arr ** 2).mean(axis=1))
    quiet = rms < thr
    gaps: list[tuple[float, float]] = []
    start = None
    for i, q in enumerate(quiet):
        if q and start is None:
            start = i
        elif not q and start is not None:
            gaps.append((start * win, i * win))
            start = None
    if start is not None:
        gaps.append((start * win, wins * win))
    return [(round(a, 3), round(b, 3)) for a, b in gaps if b - a >= min_len]


def plan_cuts(gaps: list[tuple[float, float]], duration: float, target: float = 0.22, min_cut: float = 0.06,
              edge: float = 0.08) -> list[tuple[float, float]]:
    """把超过 target 的停顿裁到 target；返回要删除的区间 [(cut_start, cut_end)]。"""
    cuts: list[tuple[float, float]] = []
    for a, b in gaps:
        if a < edge or b > duration - edge:
            continue
        L = b - a
        if L <= target + min_cut:
            continue
        keep_before = target * 0.45
        keep_after = target * 0.55
        cs = a + keep_before
        ce = b - keep_after
        if ce - cs >= min_cut:
            cuts.append((round(cs, 3), round(ce, 3)))
    # 合并重叠
    merged: list[tuple[float, float]] = []
    for cs, ce in cuts:
        if merged and cs <= merged[-1][1] + 0.01:
            merged[-1] = (merged[-1][0], max(merged[-1][1], ce))
        else:
            merged.append((cs, ce))
    return merged


def keep_segments(duration: float, cuts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    segs: list[tuple[float, float]] = []
    cur = 0.0
    for cs, ce in cuts:
        if cs > cur + 0.01:
            segs.append((round(cur, 3), round(cs, 3)))
        cur = max(cur, ce)
    if duration - cur > 0.01:
        segs.append((round(cur, 3), round(duration, 3)))
    return segs


def remap_time(t: float, cuts: list[tuple[float, float]]) -> float:
    """把原时间映射到裁剪后的时间。"""
    shift = 0.0
    for cs, ce in cuts:
        if t >= ce:
            shift += ce - cs
        elif t > cs:
            return round(cs - shift, 3)
        else:
            break
    return round(t - shift, 3)


def remap_subs(subs: list[dict[str, Any]], cuts: list[tuple[float, float]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for it in subs:
        st = remap_time(float(it.get("start", 0.0)), cuts)
        en = remap_time(float(it.get("end", 0.0)), cuts)
        if en - st < 0.15:
            en = round(st + 0.15, 3)
        out.append({"start": st, "end": en, "text": str(it.get("text", ""))})
    # 防止相邻重叠
    for i in range(len(out) - 1):
        if out[i]["end"] > out[i + 1]["start"]:
            out[i]["end"] = max(out[i]["start"] + 0.2, out[i + 1]["start"])
    return out


def tighten_video(src: str | Path, out: str | Path, cuts: list[tuple[float, float]], duration: float, *, fps: int = 30,
                  crf: int = 16) -> Path:
    """按 cuts 裁剪视频（视频+音频同步裁剪）并拼接。"""
    src, out = Path(src), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    segs = keep_segments(duration, cuts)
    if not cuts or len(segs) <= 1:
        if src.resolve() != out.resolve():
            _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-c", "copy", str(out)])
        return out
    fc: list[str] = []
    labels: list[str] = []
    for i, (s, e) in enumerate(segs):
        fc.append(f"[0:v]trim=start={s:.3f}:end={e:.3f},setpts=PTS-STARTPTS[v{i}]")
        fc.append(f"[0:a]atrim=start={s:.3f}:end={e:.3f},asetpts=PTS-STARTPTS[a{i}]")
        labels.append(f"[v{i}][a{i}]")
    fc.append("".join(labels) + f"concat=n={len(segs)}:v=1:a=1[v][a]")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-filter_complex", ";".join(fc), "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-r", str(fps),
           "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)]
    r = _run(cmd)
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError("停顿收紧失败：" + (r.stderr or "")[-400:])
    return out


# ---------------------------------------------------------------- 配图排期

def auto_plan_shots(subs: list[dict[str, Any]], image_files: list[str], duration: float, *, fade: float = 0.4,
                    lead: float = 0.10) -> list[dict[str, Any]]:
    """把配图平均分配到句子边界：每张图从某条字幕开始前 lead 秒切入，到下一张图起点结束。"""
    if not subs or not image_files:
        return []
    n = len(image_files)
    used: set[int] = set()
    idxs: list[int] = []
    for k in range(1, n + 1):
        target = duration * k / (n + 1)
        best, best_d = None, 1e9
        for i, it in enumerate(subs):
            if i in used:
                continue
            d = abs(float(it["start"]) - target)
            if d < best_d:
                best, best_d = i, d
        if best is None:
            break
        used.add(best)
        idxs.append(best)
    idxs.sort()
    shots: list[dict[str, Any]] = []
    for j, idx in enumerate(idxs):
        st = max(0.0, float(subs[idx]["start"]) - lead)
        en = duration if j + 1 >= len(idxs) else max(st + 0.8, float(subs[idxs[j + 1]]["start"]) - lead)
        shots.append({"file": image_files[j], "start": round(st, 3), "end": round(en, 3), "fade": fade})
    return shots


def normalize_shots(shots: list[dict[str, Any]], duration: float, *, fade: float = 0.4) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for s in shots:
        try:
            st = max(0.0, float(s.get("start", 0)))
            en = min(duration, float(s.get("end", duration)))
        except Exception:  # noqa: BLE001
            continue
        if en - st < 0.5:
            continue
        out.append({"file": str(s.get("file") or ""), "start": round(st, 3), "end": round(en, 3),
                    "fade": float(s.get("fade", fade) or fade)})
    out.sort(key=lambda x: x["start"])
    # 去重叠
    for i in range(len(out) - 1):
        if out[i]["end"] > out[i + 1]["start"] + 0.05:
            out[i]["end"] = round(out[i + 1]["start"], 3)
    return [s for s in out if s["end"] - s["start"] >= 0.5]


# ---------------------------------------------------------------- ASS（字幕/标题/收尾大字）

def _ass_color(hex_color: str, default: str = "#FFFFFF") -> str:
    h = str(hex_color or default).strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = default.lstrip("#")
    try:
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:  # noqa: BLE001
        r, g, b = 255, 255, 255
    return f"&H{b:02X}{g:02X}{r:02X}&"


def _ts(x: float) -> str:
    x = max(0.0, float(x))
    h = int(x // 3600)
    m = int((x % 3600) // 60)
    s = x % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(s: str) -> str:
    return str(s or "").replace("\\", "＼").replace("{", "｛").replace("}", "｝").replace("\n", " ")


def timeline_ass(
    subs: list[dict[str, Any]],
    *,
    width: int,
    height: int,
    duration: float,
    sub_font: str = "Microsoft YaHei",
    sub_size: int = 54,
    sub_color: str = "#FFFFFF",
    sub_outline_color: str = "#000000",
    sub_outline_w: float = 2.4,
    sub_x: float = 50.0,
    sub_y: float = 86.0,
    sub_fad: int = 120,
    title_enabled: bool = True,
    title_text: str = "",
    title_font: str = "STXingkai",
    title_size: int = 68,
    title_color: str = "#F5E1A4",
    title_outline_color: str = "#000000",
    title_outline_w: float = 2.8,
    title_y: float = 5.5,
    title_start: float = 0.55,
    title_end: float = 4.2,
    ending_enabled: bool = False,
    ending_text: str = "",
    ending_font: str = "STXingkai",
    ending_size: int = 200,
    ending_color: str = "#F5E1A4",
    ending_outline_color: str = "#000000",
    ending_outline_w: float = 3.5,
    ending_start: float | None = None,
) -> str:
    """生成带 字幕 / 标题 / 收尾大字 的 ASS 文本（按百分比定位）。"""
    c_sub, o_sub = _ass_color(sub_color), _ass_color(sub_outline_color)
    c_ttl, o_ttl = _ass_color(title_color), _ass_color(title_outline_color)
    c_end, o_end = _ass_color(ending_color), _ass_color(ending_outline_color)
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
        f"Style: Sub,{sub_font},{int(sub_size)},{c_sub},{c_sub},{o_sub},&H8C000000,0,0,0,0,100,100,1.5,0,1,{sub_outline_w},0.9,5,10,10,10,1",
        f"Style: Title,{title_font},{int(title_size)},{c_ttl},{c_ttl},{o_ttl},&H96000000,0,0,0,0,100,100,2,0,1,{title_outline_w},1.4,8,10,10,10,1",
        f"Style: Big,{ending_font},{int(ending_size)},{c_end},{c_end},{o_end},&H96000000,0,0,0,0,100,100,6,0,1,{ending_outline_w},2,5,10,10,10,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events: list[str] = []
    sx = int(round(width * max(0.0, min(100.0, float(sub_x))) / 100.0))
    sy = int(round(height * max(0.0, min(100.0, float(sub_y))) / 100.0))
    ty = int(round(height * max(0.0, min(100.0, float(title_y))) / 100.0))
    if title_enabled and str(title_text or "").strip():
        raw_lines = [x.strip() for x in str(title_text).splitlines() if x.strip()] or [str(title_text).strip()]
        wrapped: list[str] = []
        for ln in raw_lines:
            units = sum(0.55 if ord(ch) < 128 else 1.0 for ch in ln)
            max_units = max(4.0, width * 0.92 / max(1, int(title_size)))
            if units <= max_units or len(raw_lines) > 1:
                wrapped.append(ln)
                continue
            n_lines = 2 if units <= max_units * 1.9 else 3
            per = units / n_lines
            cur, acc = "", 0.0
            for ch in ln:
                wch = 0.55 if ord(ch) < 128 else 1.0
                if acc + wch > per + 0.5 and cur and len(wrapped) < n_lines - 1:
                    wrapped.append(cur)
                    cur, acc = "", 0.0
                cur += ch
                acc += wch
            if cur:
                wrapped.append(cur)
        t_esc = "\\N".join(_esc(x) for x in wrapped)
        events.append(
            f"Dialogue: 1,{_ts(title_start)},{_ts(min(duration, title_end))},Title,,0,0,0,,{{\\pos({width // 2},{ty})\\fad(320,320)}}{t_esc}"
        )
    for i, it in enumerate(subs):
        t0 = float(it.get("start", 0.0))
        t1 = float(it.get("end", t0 + 0.5))
        if i + 1 < len(subs):
            nxt = float(subs[i + 1].get("start", t1))
            if nxt > t0 + 0.08:
                t1 = min(t1, nxt)
        if t1 <= t0:
            t1 = t0 + 0.3
        events.append(
            f"Dialogue: 0,{_ts(t0)},{_ts(t1)},Sub,,0,0,0,,{{\\pos({sx},{sy})\\fad({sub_fad},{sub_fad})}}{_esc(it.get('text', ''))}"
        )
    if ending_enabled and str(ending_text or "").strip():
        es = float(ending_start) if ending_start is not None else max(0.0, duration - 1.6)
        es = max(0.0, min(es, duration - 0.3))
        events.append(
            f"Dialogue: 2,{_ts(es)},{_ts(duration)},Big,,0,0,0,,{{\\an5\\pos({width // 2},{int(height * 0.41)})\\fad(260,420)\\fscx118\\fscy118\\t(0,260,\\fscx100\\fscy100)}}{_esc(ending_text)}"
        )
    return "\n".join(head + events) + "\n"


# ---------------------------------------------------------------- BGM（古筝拨弦，内置合成）

def synth_guzheng(out_path: str | Path, duration: float = 90.0) -> str:
    """程序合成一段安静的古筝拨弦垫乐（Karplus-Strong，D 宫五声音阶）。"""
    import numpy as np

    sr = 48000
    n = int(sr * duration)
    rng = np.random.default_rng(20261219)

    def ks_pluck(freq: float, dur: float, decay: float = 0.9975, seed: int = 0, soft: float = 0.55):
        nn = int(dur * sr)
        npd = max(2, int(round(sr / freq)))
        r2 = np.random.default_rng(seed)
        buf = r2.uniform(-1, 1, npd)
        for _ in range(2):
            buf = soft * buf + (1 - soft) * np.roll(buf, 1)
        out = np.zeros(nn)
        idx = 0
        prev = 0.0
        for i in range(nn):
            v = buf[idx]
            out[i] = v
            nv = decay * 0.5 * (v + prev)
            prev = v
            buf[idx] = nv
            idx += 1
            if idx == npd:
                idx = 0
        a = int(0.004 * sr)
        out[:a] *= np.linspace(0, 1, a)
        return out

    L = np.zeros(n)
    R = np.zeros(n)

    def add(sig, start, amp, pan):
        s = int(start * sr)
        if s >= n:
            return
        m = min(len(sig), n - s)
        gl = math.sqrt((1 - pan) / 2)
        gr = math.sqrt((1 + pan) / 2)
        L[s:s + m] += sig[:m] * amp * gl
        R[s:s + m] += sig[:m] * amp * gr

    D3, E3, Fs3, A3, B3 = 146.83, 164.81, 185.00, 220.00, 246.94
    D4, E4, Fs4, A4, B4 = 293.66, 329.63, 369.99, 440.00, 493.88
    D5, A5 = 587.33, 880.00
    step = 0.70
    patterns = [
        [D3, None, D4, A4, Fs4, None, E4, D4],
        [A3, None, E4, B4, A4, None, Fs4, E4],
        [D3, None, A4, D5, B4, A4, Fs4, None],
        [B3, None, Fs4, E4, D4, None, E4, A3],
    ]
    t = 0.0
    k = 0
    while t < duration - 3.0:
        pat = patterns[(k // 8) % len(patterns)]
        for i, f in enumerate(pat):
            tt = t + i * step
            if tt > duration - 4.0:
                break
            if tt < 8.0 and i % 2 == 1:
                continue
            if f is not None:
                amp = 0.62 + 0.10 * rng.random()
                if i == 0:
                    amp *= 1.12
                pan = 0.35 if (i % 2 == 0) else -0.35
                add(ks_pluck(f, 4.0, 0.9975, int(tt * 100), 0.55), tt, amp * 0.33, pan)
                if i in (2, 3) and rng.random() < 0.5:
                    add(ks_pluck(f * 2, 2.4, 0.996, int(tt * 77), 0.6), tt + 0.02, amp * 0.10, -pan)
        t += len(pat) * step
        k += 1

    x = np.arange(n) / sr
    drone = 0.075 * np.sin(2 * np.pi * 73.42 * x) + 0.045 * np.sin(2 * np.pi * 110.0 * x + 0.5)
    drone *= 0.65 + 0.35 * np.sin(2 * np.pi * 0.07 * x)
    L += drone
    R += drone

    ir_n = int(2.2 * sr)
    ir = rng.standard_normal(ir_n) * np.exp(-np.arange(ir_n) / (0.55 * sr))
    ir[: int(0.012 * sr)] = 0
    ir /= np.sqrt(np.sum(ir ** 2))

    def rev(sig):
        m = len(sig) + ir_n - 1
        nfft = 1 << (m - 1).bit_length()
        return np.fft.irfft(np.fft.rfft(sig, nfft) * np.fft.rfft(ir, nfft), nfft)[: len(sig)]

    mL = 0.75 * L + 0.45 * rev(L)
    mR = 0.75 * R + 0.45 * rev(R)
    fi = int(2.0 * sr)
    fo = int(3.5 * sr)
    mL[:fi] *= np.linspace(0, 1, fi)
    mR[:fi] *= np.linspace(0, 1, fi)
    mL[-fo:] *= np.linspace(1, 0, fo)
    mR[-fo:] *= np.linspace(1, 0, fo)
    peak = max(float(np.abs(mL).max()), float(np.abs(mR).max())) or 1.0
    sc = 0.82 / peak
    mL *= sc
    mR *= sc
    stereo = np.empty(n * 2, dtype=np.float64)
    stereo[0::2] = mL
    stereo[1::2] = mR
    pcm = (np.clip(stereo, -1, 1) * 32767).astype(np.int16)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return str(out_path)


# ---------------------------------------------------------------- 成片合成

def render_timeline(
    base_video: str | Path,
    shots: list[dict[str, Any]],
    ass_path: str | Path,
    out_path: str | Path,
    *,
    width: int,
    height: int,
    duration: float,
    fps: int = 30,
    crf: int = 20,
    bgm: str | Path | None = None,
    bgm_vol: float = 0.12,
    bgm_fade_in: float = 2.0,
    bgm_fade_out: float = 3.4,
    workdir: str | Path | None = None,
) -> Path:
    """合成：主视频 + 配图空镜叠化 + ASS 字幕 + BGM 混音。"""
    base_video, out_path = Path(base_video), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(workdir) if workdir else Path(ass_path).parent
    ass_name = Path(ass_path).name
    cmd: list[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(base_video)]
    for s in shots:
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration:.3f}", "-i", str(s["file"])]
    bgm_idx = None
    if bgm:
        bgm_idx = 1 + len(shots)
        cmd += ["-i", str(bgm)]

    fc: list[str] = []
    fc.append(f"[0:v]fps={fps},scale={width}:{height},format=yuv420p[base]")
    prev = "base"
    for i, s in enumerate(shots):
        idx = 1 + i
        st, en, fd = float(s["start"]), float(s["end"]), float(s.get("fade", 0.4) or 0.4)
        fd = max(0.05, min(fd, (en - st) / 2))
        f = f"[{idx}:v]scale={width}:{height},format=rgba"
        f += f",fade=t=in:st={st:.3f}:d={fd:.3f}:alpha=1"
        if en < duration - 0.05:
            f += f",fade=t=out:st={en - fd:.3f}:d={fd:.3f}:alpha=1"
        f += f"[ov{i}]"
        fc.append(f)
        fc.append(f"[{prev}][ov{i}]overlay=0:0:enable='between(t,{st:.3f},{en:.3f})':eof_action=pass[v{i}]")
        prev = f"v{i}"
    fc.append(f"[{prev}]ass={ass_name}:fontsdir='C\\:/Windows/Fonts',format=yuv420p[vout]")
    if bgm_idx is not None:
        fc.append("[0:a]aresample=48000,volume=1.0[a0]")
        fc.append(
            f"[{bgm_idx}:a]aresample=48000,volume={bgm_vol:.3f},afade=t=in:st=0:d={bgm_fade_in:.2f},"
            f"afade=t=out:st={max(0.0, duration - bgm_fade_out - 0.1):.2f}:d={bgm_fade_out:.2f},atrim=0:{duration:.3f}[bg]"
        )
        fc.append("[a0][bg]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]")
    else:
        fc.append("[0:a]aresample=48000[aout]")
    cmd += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]"]
    cmd += ["-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
            "-r", str(fps), "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out_path)]
    r = _run(cmd, cwd=str(work))
    if r.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
        raise RuntimeError("时间轴合成失败：" + (r.stderr or "")[-600:])
    return out_path


# ---------------------------------------------------------------- 质检

def audio_loudness(path: str | Path) -> float | None:
    """返回 EBU R128 综合响度 (LUFS)。"""
    r = _run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128=framelog=quiet", "-f", "null", "-"], timeout=600)
    val = None
    for line in (r.stderr or "").splitlines():
        s = line.strip()
        if s.startswith("I:"):
            try:
                val = float(s.split()[1])
            except Exception:  # noqa: BLE001
                pass
    return val


def contact_sheet(video: str | Path, out_jpg: str | Path, interval: float = 2.0, cols: int = 8) -> Path:
    """每 interval 秒抽一帧拼成联系表（供人工/模型审看）。"""
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    fps_expr = f"1/{interval:g}"
    r = _run(["ffmpeg", "-y", "-v", "error", "-i", str(video), "-vf", f"fps={fps_expr},scale=192:-1,tile={cols}x8:padding=4:margin=4",
              "-frames:v", "1", str(out_jpg)], timeout=600)
    if r.returncode != 0:
        raise RuntimeError("抽帧拼图失败：" + (r.stderr or "")[-300:])
    return out_jpg
