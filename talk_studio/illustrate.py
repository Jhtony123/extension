"""talk_studio 配图生成（可选）：本地 ComfyUI（MOSS 文生图） / RunningHub 文生图应用。

由 actions.illustrate 调用；两个 provider 都返回生成的本地图片路径。
"""
from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

COMFY_BASE = "http://127.0.0.1:8188"

# MOSS 文生图 API 工作流（本机 ComfyUI；6 步 KSampler，9:16 1MP）
MOSS_NEG = (
    "Low quality, poor resolution, blurry, noisy, pixelated, distorted, deformed, warping, structural errors, "
    "incorrect proportions, missing limbs, extra limbs, missing fingers, extra fingers, body deformities, "
    "inconsistent artistic style, uncoordinated background, extra elements, chaotic background, repeated patterns, rendering errors"
)


def moss_graph(prompt: str, seed: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["7", 0]}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": MOSS_NEG, "clip": ["7", 0]}},
        "7": {"class_type": "CLIPLoader", "inputs": {"clip_name": "moss\\Qwen3.5_9B_ultra_uncensored_heretic_int8_convrot_gptq_bf16norms.safetensors", "type": "moss_image", "device": "default"}},
        "12": {"class_type": "UNETLoader", "inputs": {"unet_name": "moss\\moss_image_sft_bf16.safetensors", "weight_dtype": "default"}},
        "95": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "moss\\KOOK-MOSS-SFT-观澜.safetensors", "strength_model": 1, "model": ["12", 0]}},
        "100": {"class_type": "LoraLoaderModelOnly", "inputs": {"lora_name": "moss\\MOSS-Image-SFT-4-steps.safetensors", "strength_model": 1, "model": ["95", 0]}},
        "19": {"class_type": "SkipLayerGuidanceDiTSimple", "inputs": {"double_layers": "", "single_layers": "22", "start_percent": 0, "end_percent": 0.5, "model": ["100", 0]}},
        "8": {"class_type": "ResolutionSelector", "inputs": {"aspect_ratio": "9:16 (Portrait Widescreen)", "megapixels": 1, "multiple": 16}},
        "15": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": ["8", 0], "height": ["8", 1], "batch_size": 1}},
        "13": {"class_type": "KSampler", "inputs": {"seed": seed, "steps": 6, "cfg": 1, "sampler_name": "euler_ancestral", "scheduler": "simple", "denoise": 1, "model": ["19", 0], "positive": ["1", 0], "negative": ["3", 0], "latent_image": ["15", 0]}},
        "4": {"class_type": "VAEDecode", "inputs": {"samples": ["13", 0], "vae": ["2", 0]}},
        "2": {"class_type": "VAELoader", "inputs": {"vae_name": "moss\\flux2-vae.safetensors"}},
        "101": {"class_type": "SaveImage", "inputs": {"images": ["4", 0], "filename_prefix": prefix}},
    }


def _post(url: str, payload: dict, timeout: int = 60) -> dict:
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _get(url: str, timeout: int = 60):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read()


def comfy_available(timeout: int = 5) -> bool:
    try:
        _get(COMFY_BASE + "/system_stats", timeout=timeout)
        return True
    except Exception:  # noqa: BLE001
        return False


def moss_t2i(prompt: str, out_path: Path, *, seed: int = 1234, prefix: str = "talkstudio/img",
             base: str = COMFY_BASE, timeout_s: int = 900) -> Path:
    """提交 MOSS 文生图到本地 ComfyUI 并等待出图，保存到 out_path。"""
    g = moss_graph(prompt, seed, prefix)
    r = _post(base + "/prompt", {"prompt": g, "client_id": "talk_studio"})
    pid = r.get("prompt_id")
    if not pid:
        raise RuntimeError("ComfyUI 提交失败：" + json.dumps(r, ensure_ascii=False)[:300])
    t0 = time.time()
    while True:
        h = json.loads(_get(f"{base}/history/{pid}").decode("utf-8"))
        if pid in h:
            break
        if time.time() - t0 > timeout_s:
            raise RuntimeError(f"ComfyUI 出图超时（{timeout_s}s）")
        time.sleep(2)
    item = h.get(pid) or {}
    outs = (item.get("outputs") or {}).get("101", {}).get("images") or []
    if not outs:
        st = item.get("status") or {}
        raise RuntimeError("ComfyUI 出图失败：" + json.dumps(st, ensure_ascii=False)[:300])
    im = outs[0]
    q = urllib.parse.urlencode({"filename": im["filename"], "subfolder": im.get("subfolder", ""), "type": im.get("type", "output")})
    data = _get(base + "/view?" + q, timeout=120)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(data)
    return out_path


def runninghub_t2i(prompt: str, out_path: Path, *, app_id: str, prompt_node: str = "214", timeout_s: int = 900,
                   rh_submit=None, rh_query=None, rh_result_url=None, rh_download=None) -> Path:
    """RunningHub 文生图 AI 应用：prompt 写入 prompt_node，轮询下载结果。"""
    if not app_id:
        raise RuntimeError("未配置 RunningHub 文生图应用 ID（设置项 rh_t2i_app_id）")
    tid = rh_submit(str(app_id), {str(prompt_node): {"value": prompt}})
    t0 = time.time()
    while True:
        q = rh_query(tid)
        url = rh_result_url(q) if q else ""
        if url:
            rh_download(url, out_path)
            return out_path
        status = str((q or {}).get("status") or "").upper()
        if status in ("FAILED", "FAIL", "ERROR", "CANCELED", "CANCELLED"):
            raise RuntimeError("RunningHub 出图失败：" + json.dumps(q, ensure_ascii=False)[:300])
        if time.time() - t0 > timeout_s:
            raise RuntimeError(f"RunningHub 出图超时（{timeout_s}s，taskId={tid}）")
        time.sleep(4)
