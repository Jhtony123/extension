"""本地 ComfyUI 数字人出片（MiniMax H3 Tela R2V：参考图 + 音轨 -> 口播视频，0 费用）。

对应工作流：ComfyUI\\user\\default\\workflows\\个人个人工作流\\Minimax_h3\\minimax_h3_tela_R2V.json
（已展平为 API 图；去掉「参考视频」，只用参考图 + 参考音频 + 六段式 Ref2VA 提示词）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

COMFY_URL = "http://127.0.0.1:8188"
ASPECT = "9:16 (Portrait Widescreen)"

# ---------------------------------------------------------------- HTTP 小工具


def _base(url: str = "") -> str:
    return (url or os.environ.get("COMFYUI_URL") or COMFY_URL).rstrip("/")


def comfy_get(path: str, url: str = "", timeout: int = 60) -> Any:
    return json.loads(urllib.request.urlopen(_base(url) + path, timeout=timeout).read())


def comfy_post(path: str, obj: dict[str, Any], url: str = "", timeout: int = 120) -> Any:
    req = urllib.request.Request(
        _base(url) + path, data=json.dumps(obj).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    raw = urllib.request.urlopen(req, timeout=timeout).read()
    if not raw.strip():
        return {}
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw.decode("utf-8", "ignore")[:400]}


def comfy_alive(url: str = "") -> dict[str, Any]:
    """返回 {ok, vram_free_gb, queue_running, queue_pending}。"""
    try:
        s = comfy_get("/system_stats", url, timeout=8)
        q = comfy_get("/queue", url, timeout=8)
        dev = (s.get("devices") or [{}])[0]
        return {
            "ok": True,
            "vram_free_gb": round(float(dev.get("vram_free") or 0) / 2 ** 30, 1),
            "vram_total_gb": round(float(dev.get("vram_total") or 0) / 2 ** 30, 1),
            "queue_running": len(q.get("queue_running") or []),
            "queue_pending": len(q.get("queue_pending") or []),
        }
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)[:200]}


def comfy_free(url: str = "", unload_models: bool = True) -> bool:
    """请求 ComfyUI 在下一段开始前卸载模型、清空显存缓存。

    等价于人工工作流末尾的 LayerUtility: PurgeVRAM V2 —— ComfyUI 收到 /free 后会打好
    unload_models / free_memory 两个队列 flag，在下一段 prompt 开跑前执行 unload + gc + soft_empty_cache。
    """
    try:
        comfy_post("/free", {"unload_models": bool(unload_models), "free_memory": True}, url, timeout=20)
        return True
    except Exception:  # noqa: BLE001
        return False


_OOM_RE = re.compile(
    r"(out of memory|OutOfMemory|Insufficient free GPU memory|would exceed allowed memory|"
    r"allocation on device|failed to allocate|not enough memory|cudaMalloc|CUDA error|"
    r"device-side assert|Tela worker exited|worker exited)",
    re.I,
)


def is_oom_error(text: str) -> bool:
    """判断 ComfyUI / Tela 返回的错误是不是显存不足（含 Tela worker 撑挂）。"""
    return bool(_OOM_RE.search(str(text or "")))


# Tela 的显存预算（MieTelaRuntimeSettings.vram_budget）：auto = 用满显卡，数字是 Tela 自己的显存上限。
# 爆显存时的降档顺序：先回到能用的最大档，再逐级收紧，逼 Tela 把权重流式化（更省显存、更慢）。
BUDGET_LADDER = ("auto", "16gb", "12gb", "8gb", "6gb")


def next_budget(current: str) -> str:
    """OOM 重试用的下一档显存预算；已经是最后一档时返回空串（不能再降）。"""
    cur = str(current or "auto").strip().lower() or "auto"
    if cur not in BUDGET_LADDER:
        return "16gb"
    i = BUDGET_LADDER.index(cur)
    if i + 1 >= len(BUDGET_LADDER):
        return ""
    return BUDGET_LADDER[i + 1]


def upload_file(local_path: Path | str, name: str | None = None, url: str = "") -> str:
    """上传图片/音频到 ComfyUI input 目录，返回 ComfyUI 里的文件名。"""
    name = name or os.path.basename(str(local_path))
    boundary = "----ts" + uuid.uuid4().hex
    content = Path(local_path).read_bytes()
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'.encode(),
        (f'--{boundary}\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\n'
         f"Content-Type: application/octet-stream\r\n\r\n").encode() + content + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    req = urllib.request.Request(
        _base(url) + "/upload/image", data=b"".join(parts),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    r = json.loads(urllib.request.urlopen(req, timeout=300).read())
    return r.get("name") or name


# ---------------------------------------------------------------- 素材预处理


def crop_avatar(src: Path | str, dst: Path | str, crop_x: float = 0.5, head_y: float = 0.24) -> tuple[int, int]:
    """把人物照裁成 9:16 竖图（768x1365）。

    crop_x：脸部中心在横图里的横向位置（0~1），裁切框以它为中心；
    head_y：头顶距裁切框上沿的比例（越大头顶留白越多）。
    """
    from PIL import Image

    im = Image.open(str(src)).convert("RGB")
    W, H = im.size
    if W * 16 < H * 9:  # 已足够窄：按 9:16 裁高度
        cw = W
        ch = round(cw * 16 / 9)
    else:
        ch = H
        cw = round(ch * 9 / 16)
    fx = crop_x * W
    fy = 0.30 * H  # 脸部大致在画面上 30% 处（横拍半身照的常见构图）
    left = max(0, min(W - cw, round(fx - cw / 2)))
    top = max(0, min(H - ch, round(fy - ch * head_y)))
    out = im.crop((left, top, left + cw, top + ch)).resize((768, 1365), Image.LANCZOS)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    out.save(str(dst), quality=93)
    return out.size


def cut_audio(src: Path | str, offset: float, dur: float, dst: Path | str) -> Path:
    """从配音里切出 [offset, offset+dur] 一段，24k 单声道 wav。"""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{offset:.3f}", "-t", f"{dur:.3f}",
           "-i", str(src), "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(dst)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    if r.returncode != 0 or not dst.is_file() or dst.stat().st_size < 1024:
        raise RuntimeError("音频切片失败：" + (r.stderr or "")[-200:])
    return dst


# ---------------------------------------------------------------- 提示词


_SENT_SPLIT = re.compile(r"(?<=[。！？!?；;…])|\n+")


def split_sentences(text: str) -> list[str]:
    raw = [s.strip() for s in _SENT_SPLIT.split(text or "") if s and s.strip()]
    out: list[str] = []
    for s in raw:
        s = s.strip(" ，,、")
        if s:
            out.append(s)
    return out


def _fmt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    return f"00:{int(sec // 60):02d}.{int(round((sec % 60) * 1000)) % 1000:03d}"


def chunk_lines(subs: list[dict[str, Any]], offset: float, dur: float, fallback_text: str = "") -> list[tuple[float, float, str]]:
    """取落在 [offset, offset+dur] 内的字幕行，返回相对本段时间的 (start, end, text)。"""
    out: list[tuple[float, float, str]] = []
    for s in subs or []:
        try:
            a = float(s.get("start") or 0) - offset
            b = float(s.get("end") or 0) - offset
            t = str(s.get("text") or "").strip()
        except Exception:  # noqa: BLE001
            continue
        if not t or b <= 0.05 or a >= dur - 0.05:
            continue
        a = max(0.0, a)
        b = min(dur, b)
        if b - a < 0.15:
            continue
        out.append((round(a, 3), round(b, 3), t))
    if not out and fallback_text:
        sents = split_sentences(fallback_text) or [fallback_text]
        n = max(1, sum(len(x) for x in sents))
        acc = 0.0
        for x in sents:
            d = dur * len(x) / n
            out.append((round(acc, 2), round(acc + d, 2), x))
            acc += d
    return out


def build_prompt(lines: list[tuple[float, float, str]], dur: float) -> str:
    """六段式 Ref2VA 提示词（口播数字人：固定机位、口型跟随音轨）。"""
    spans = []
    for a, b, t in lines:
        clean = t.strip().replace("\n", " ")
        spans.append(f"{_fmt_ts(a)}-{_fmt_ts(b)}: <Subject 1> keeps looking into the lens and speaks in sync with <Audio 1>: <d>[Chinese] {clean}</d>")
    if not spans:
        spans.append(f"00:00.000-{_fmt_ts(dur)}: <Subject 1> keeps looking into the lens and speaks in sync with <Audio 1>.")
    body = "\n".join(spans)
    total = _fmt_ts(dur)
    return (
        "subject_definitions:\n"
        "<Subject 1> is the person in <Picture 1>: the same face, hairstyle, headwear, outfit and accessories as shown there, "
        "sitting naturally and facing the camera. <Subject 1> speaks Mandarin Chinese in a relaxed, confident, conversational tone.\n"
        "<Picture 1> is the portrait anchor for <Subject 1>: a vertical 9:16 medium shot from head to waist with the same framing, "
        "the same background, props, furniture and lighting as shown in the picture.\n"
        "<Audio 1> is the voice track of <Subject 1> speaking Mandarin Chinese close to the microphone with clear, natural delivery.\n\n"
        "summary:\n"
        f"A single continuous {dur:.2f}-second vertical 9:16 talking-head shot. <Subject 1> from <Picture 1> stays seated in the same "
        "place and delivers the Mandarin speech carried by <Audio 1>, lips, jaw and facial expressions moving in exact sync with the "
        "voice track. Fixed eye-level camera, same indoor lighting as <Picture 1>, no cuts.\n\n"
        "retention_analysis:\n"
        "<Picture 1> is fully retained as the opening frame and the identity, wardrobe, pose, background and lighting anchor for the "
        "whole shot: same clothes, same hair and headwear, same background objects, same camera angle, same soft light and same "
        "9:16 framing throughout. <Audio 1> is kept unchanged as the only voice in the video; the speaker's lip movements, mouth "
        "shapes, jaw motion, blinks and micro-expressions follow <Audio 1> beat by beat.\n\n"
        f"detailed_description:\n[Shot 1] 00:00.000-{total} Fixed eye-level medium shot, 9:16 vertical, of <Subject 1> seated exactly "
        "as composed in <Picture 1>, the same background behind, the camera still with only a very slight natural handheld breathing. "
        "His eyes stay on the lens, his eyebrows and head move slightly on the stressed words, he blinks naturally and gives small "
        "nods; his lips and jaw move in sync with <Audio 1>.\n"
        f"{body}\n"
        f"The instant <Subject 1> finishes the last syllable his lips stay closed and he holds a calm confident look toward the camera "
        f"until {total}.\n\n"
        "overall_soundscape:\n"
        "Clean quiet indoor room tone, soft natural room ambience, no echo. The clear voice of <Subject 1> from <Audio 1> is the "
        "dominant sound, close and dry like a lapel microphone.\n\n"
        "non_diegetic_music:\n"
        "No background music, no added sound effects, no captions, no on-screen text, no watermark.\n"
    )


# ---------------------------------------------------------------- API 图


def build_api(*, image_name: str, audio_name: str, dur: float, prompt: str, seed: int,
              prefix: str = "ts_dh", vram_budget: str = "16gb") -> dict[str, Any]:
    """Mie-Tela MiniMax H3 Ref2VA 最小可用 API 图（参考图 + 音轨，无参考视频）。"""
    return {
        "1": {"class_type": "MieTelaAddLoRA", "inputs": {
            "lora": "Minimax_h3\\pika_h3_flex_turbo_8step_hd_ref2va.safetensors", "strength": 1, "apply_mode": "auto"}},
        "2": {"class_type": "MieTelaH3Models", "inputs": {
            "checkpoint": "minimax_h3\\minimax_h3_hybrid_fl2va_ref2va_b30-49-int8.safetensors",
            "text_encoder": "minimax_h3\\qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors",
            "video_vae": "MinimaxH3\\minimax_h3_video_vae_int8_convrot.safetensors",
            "audio_vae": "MinimaxH3\\minimax_h3_audio_vae_fp32.safetensors",
            "lora_stack": ["1", 0]}},
        "12": {"class_type": "MieTelaRuntimeSettings", "inputs": {
            "vram_budget": vram_budget, "custom_vram_budget": "", "attention_mode": "spark", "vae_tileshare": False}},
        "15": {"class_type": "MieTelaNativeUpscaleSettings", "inputs": {
            "upscale_model": "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors", "mode": "M+N", "scale": 2,
            "refine_denoise": 0.2, "low_res_steps": 4, "high_res_steps": 2, "split_sigma": 0, "options": ["12", 0]}},
        "87": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "100": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": ASPECT, "megapixels": 0.5, "multiple": 32}},
        "119": {"class_type": "String-🔬", "inputs": {"value": prompt}},
        "132": {"class_type": "VHS_VideoCombine", "inputs": {
            "frame_rate": 24, "loop_count": 0, "filename_prefix": prefix, "format": "video/h264-mp4",
            "pix_fmt": "yuv420p", "crf": 19, "save_metadata": True, "trim_to_audio": False, "pingpong": False,
            "save_output": True, "images": ["178", 0], "audio": ["179", 1]}},
        "139": {"class_type": "EmptyMiniMaxH3LatentAV", "inputs": {"width": ["100", 0], "height": ["100", 1], "length": ["150", 1]}},
        "149": {"class_type": "PrimitiveFloat", "inputs": {"value": round(float(dur), 3)}},
        "150": {"class_type": "ComfyMathExpression", "inputs": {
            "expression": "max(5, round(a * 24)) + (5 - (max(5, round(a * 24)) % 17)) % 17", "values.a": ["149", 0]}},
        "177": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": ASPECT, "megapixels": 2, "multiple": 32}},
        "178": {"class_type": "RTXVideoSuperResolution", "inputs": {
            "resize_type": "target dimensions", "resize_type.width": ["177", 0], "resize_type.height": ["177", 1],
            "quality": "ULTRA", "strength": 1, "image_encoding": "8-bit RGB", "images": ["179", 2]}},
        "179": {"class_type": "MieTelaRef2VASamplerV2", "inputs": {
            "start_from": "empty latent", "seed": int(seed), "steps": 6, "sampler": "pika_6", "scheduler": "default",
            "denoise": 1, "video_shift": 12, "audio_shift": 3, "model": ["2", 0], "prompt": ["119", 0],
            "samples": ["139", 0], "references": ["180", 0], "options": ["15", 0]}},
        "180": {"class_type": "MieTelaRef2VAReferences", "inputs": {
            "reference_images.ref_image_0": ["87", 0], "source_audio": ["187", 0]}},
        "187": {"class_type": "VHS_LoadAudioUpload", "inputs": {"audio": audio_name, "start_time": 0, "duration": ["149", 0]}},
    }


def submit(api: dict[str, Any], url: str = "") -> str:
    r = comfy_post("/prompt", {"prompt": api, "client_id": uuid.uuid4().hex}, url)
    if "prompt_id" not in r:
        raise RuntimeError("ComfyUI 拒收任务：" + json.dumps(r, ensure_ascii=False)[:600])
    return str(r["prompt_id"])


def job_state(prompt_id: str, url: str = "") -> dict[str, Any]:
    """返回 {state: running|done|error, file?: (filename, subfolder, type), error?: str}。"""
    try:
        h = comfy_get("/history/" + urllib.parse.quote(prompt_id), url, timeout=30)
    except Exception as exc:  # noqa: BLE001
        return {"state": "running", "note": f"查询失败（将重试）：{exc}"}
    if prompt_id not in h:
        return {"state": "running"}
    ent = h[prompt_id]
    s = ent.get("status") or {}
    if s.get("completed") or s.get("status_str") == "success":
        cands: list[tuple[str, str, str]] = []
        for arr in (ent.get("outputs") or {}).values():
            for f in (arr.get("gifs") or []) + (arr.get("videos") or []) + (arr.get("images") or []):
                fn = str(f.get("filename") or "")
                if fn.lower().endswith((".mp4", ".webm", ".mov")):
                    cands.append((fn, str(f.get("subfolder") or ""), str(f.get("type") or "output")))
        if not cands:
            return {"state": "error", "error": "任务完成但没有视频产物"}
        return {"state": "done", "file": cands[0]}
    if s.get("status_str") == "error":
        msg = "ComfyUI 执行失败"
        for m in s.get("messages") or []:
            if isinstance(m, list) and len(m) > 1 and isinstance(m[1], dict):
                em = m[1].get("exception_message") or ""
                nt = m[1].get("node_type") or ""
                if em:
                    msg = f"{nt}: {em}"[:240]
        return {"state": "error", "error": msg}
    return {"state": "running"}


def download(file_tuple: tuple[str, str, str], dst: Path, url: str = "") -> Path:
    fn, sub, tp = file_tuple
    q = urllib.parse.urlencode({"filename": fn, "subfolder": sub, "type": tp})
    data = urllib.request.urlopen(_base(url) + "/view?" + q, timeout=600).read()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return dst
