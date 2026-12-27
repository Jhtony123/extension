"""Compile white-model scene DSL → scene + anim (metres, Y-up)."""
from __future__ import annotations

import math
from typing import Any

WM_PRIMS = ("box", "sphere", "cylinder", "capsule", "wedge", "cone", "torus")
WM_RATIOS = ("16:9", "9:16", "1:1", "4:3", "2.39:1")
DEFAULT_DURATION = 6
DEFAULT_FPS = 30
DEFAULT_FOV = 42
DEFAULT_GROUND = 16.0
TERRAIN_SIZE = 32
TERRAIN_SEGMENTS = 32
TERRAIN_MIN_H = -6.0
TERRAIN_MAX_H = 8.0
MIN_SIZE = 0.05
MAX_SIZE = 80.0
DEFAULT_CAM_POS = (4.0, 1.6, 6.0)
DEFAULT_CAM_LOOK = (0.0, 1.4, 0.0)

FIGURE_ALIASES = {
    "stand": "human-stand",
    "walk": "human-walk",
    "run": "human-run",
    "sit": "human-sit",
    "point": "human-point",
    "handsUp": "human-handsUp",
    "lean": "human-lean",
    "crouch": "human-crouch",
    "human": "human-stand",
}

# Proxy bounding boxes (metres) so the graph has a readable massing even
# before the UI expands a figure into mould parts.
FIGURE_PROXY: dict[str, tuple[float, float, float]] = {
    "human-stand": (0.5, 1.75, 0.4),
    "human-walk": (0.55, 1.75, 0.55),
    "human-run": (0.6, 1.7, 0.7),
    "human-sit": (0.55, 1.15, 0.7),
    "human-point": (0.5, 1.75, 0.7),
    "human-handsUp": (0.7, 2.1, 0.4),
    "human-lean": (0.55, 1.7, 0.5),
    "human-crouch": (0.55, 1.15, 0.55),
    "crowd-3": (2.6, 1.75, 1.6),
    "prop-chair": (0.5, 0.9, 0.52),
    "prop-table": (1.5, 0.74, 0.8),
    "prop-car": (1.8, 1.45, 4.3),
    "prop-tree": (2.4, 4.2, 2.4),
    "prop-lamp": (0.45, 4.25, 0.45),
    "prop-crate": (0.8, 0.8, 0.8),
    "prop-barrel": (0.58, 0.9, 0.58),
    "prop-stairs": (1.4, 1.0, 1.6),
    "prop-arch": (2.2, 2.6, 0.5),
    "prop-dog": (0.7, 0.55, 1.0),
    "block-cube1m": (1.0, 1.0, 1.0),
    "block-room": (6.0, 3.0, 8.0),
    "block-wall": (4.0, 3.0, 0.2),
    "block-building": (8.0, 12.0, 8.0),
    "block-podium": (3.0, 0.4, 3.0),
    "block-column": (0.4, 3.0, 0.4),
    "block-beam": (4.0, 0.3, 0.3),
    "block-doorway": (2.0, 2.4, 0.3),
    "block-steps3": (2.0, 0.48, 1.8),
}

KNOWN_FIGURES = frozenset(FIGURE_PROXY) | frozenset(FIGURE_ALIASES)

PRIM_SIZE = {
    "box": (1.0, 1.0, 1.0),
    "sphere": (0.6, 0.6, 0.6),
    "cylinder": (0.5, 1.0, 0.5),
    "capsule": (0.36, 1.7, 0.36),
    "cone": (0.6, 1.0, 0.6),
    "torus": (0.9, 0.24, 0.9),
    "wedge": (1.2, 0.8, 1.2),
}

REF_PROMPT = (
    "视频1 是灰盒 previz：只继承镜头路径、取景、体块站位与角色位移；"
    "不要继承灰模材质、线框或网格地面。身份、服装与场地以其它参考图为准。"
)


def _num(v: Any, name: str) -> float:
    try:
        if isinstance(v, bool):
            raise TypeError
        return float(v)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 应为数字") from exc


def _vec3(raw: Any, name: str, default: tuple[float, float, float] | None = None) -> dict[str, float]:
    if raw is None and default is not None:
        x, y, z = default
        return {"x": x, "y": y, "z": z}
    if isinstance(raw, dict) and all(k in raw for k in ("x", "y", "z")):
        return {
            "x": _num(raw["x"], f"{name}.x"),
            "y": _num(raw["y"], f"{name}.y"),
            "z": _num(raw["z"], f"{name}.z"),
        }
    if not isinstance(raw, (list, tuple)) or len(raw) != 3:
        if default is not None:
            x, y, z = default
            return {"x": x, "y": y, "z": z}
        raise ValueError(f"{name} 须为 [x, y, z] 米，或 {{x,y,z}}")
    return {
        "x": _num(raw[0], f"{name}[0]"),
        "y": _num(raw[1], f"{name}[1]"),
        "z": _num(raw[2], f"{name}[2]"),
    }


def _clamp_size(s: dict[str, float], name: str) -> dict[str, float]:
    out = {}
    for k in ("x", "y", "z"):
        v = s[k]
        if v < MIN_SIZE:
            raise ValueError(f"{name}.{k} 过小（最小 {MIN_SIZE}m）")
        if v > MAX_SIZE:
            raise ValueError(f"{name}.{k} 过大（最大 {MAX_SIZE}m）")
        out[k] = v
    return out


def resolve_figure_id(raw: str) -> str:
    text = str(raw or "").strip()
    if not text:
        raise ValueError("figure 不能为空")
    mapped = FIGURE_ALIASES.get(text, text)
    if mapped not in FIGURE_PROXY:
        raise ValueError(f"未知 figure: {text}")
    return mapped


def default_camera() -> dict[str, Any]:
    return {
        "pos": {"x": DEFAULT_CAM_POS[0], "y": DEFAULT_CAM_POS[1], "z": DEFAULT_CAM_POS[2]},
        "target": {"x": DEFAULT_CAM_LOOK[0], "y": DEFAULT_CAM_LOOK[1], "z": DEFAULT_CAM_LOOK[2]},
        "fov": DEFAULT_FOV,
    }


def empty_scene() -> dict[str, Any]:
    return {"boxes": [], "ground": DEFAULT_GROUND, "grid": True, "terrain": default_terrain()}


def default_terrain(size: float = TERRAIN_SIZE, segments: int = TERRAIN_SEGMENTS) -> dict[str, Any]:
    seg = max(4, min(64, int(segments)))
    n = (seg + 1) * (seg + 1)
    return {"size": float(size), "segments": seg, "heights": [0.0] * n}


def _terrain_height(terrain: dict[str, Any], x: float, z: float) -> float:
    size = float(terrain.get("size") or TERRAIN_SIZE)
    seg = int(terrain.get("segments") or TERRAIN_SEGMENTS)
    heights = terrain.get("heights") or []
    half = size / 2.0
    u = (x + half) / size
    v = (z + half) / size
    if u < 0 or v < 0 or u > 1 or v > 1:
        return 0.0
    fx = u * seg
    fz = v * seg
    x0 = int(fx)
    z0 = int(fz)
    x1 = min(seg, x0 + 1)
    z1 = min(seg, z0 + 1)
    tx = fx - x0
    tz = fz - z0
    n = seg + 1

    def h(ix: int, iz: int) -> float:
        i = iz * n + ix
        if i < 0 or i >= len(heights):
            return 0.0
        try:
            return float(heights[i])
        except (TypeError, ValueError):
            return 0.0

    return (
        h(x0, z0) * (1 - tx) * (1 - tz)
        + h(x1, z0) * tx * (1 - tz)
        + h(x0, z1) * (1 - tx) * tz
        + h(x1, z1) * tx * tz
    )


def _stamp_terrain(
    terrain: dict[str, Any],
    kind: str,
    x: float,
    z: float,
    radius: float,
    height: float,
) -> dict[str, Any]:
    seg = int(terrain.get("segments") or TERRAIN_SEGMENTS)
    size = float(terrain.get("size") or TERRAIN_SIZE)
    n = seg + 1
    heights = [float(v or 0) for v in (terrain.get("heights") or [0.0] * (n * n))]
    if len(heights) < n * n:
        heights.extend([0.0] * (n * n - len(heights)))
    r = max(0.4, min(16.0, float(radius)))
    amp = max(0.05, min(6.0, float(height)))
    sigma = max(0.15, r * 0.45)
    half = size / 2.0
    reach2 = (r * 2.4) ** 2
    for iz in range(n):
        wz = -half + (iz / seg) * size
        dz = wz - z
        for ix in range(n):
            wx = -half + (ix / seg) * size
            dx = wx - x
            d2 = dx * dx + dz * dz
            if d2 > reach2:
                continue
            w = math.exp(-d2 / (2.0 * sigma * sigma))
            i = iz * n + ix
            cur = heights[i]
            if kind == "flatten":
                heights[i] = cur * (1.0 - w)
            else:
                signed = -amp if kind == "crater" else amp
                nxt = cur + signed * w
                heights[i] = max(TERRAIN_MIN_H, min(TERRAIN_MAX_H, nxt))
    return {"size": size, "segments": seg, "heights": heights}


def apply_terrain_stamps(terrain: dict[str, Any], stamps: list[Any]) -> dict[str, Any]:
    next_t = dict(terrain)
    for item in stamps:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "hill").strip()
        if kind not in {"hill", "crater", "flatten"}:
            kind = "hill"
        at = item.get("at")
        if isinstance(at, dict):
            px = float(at.get("x") or 0)
            pz_raw = at.get("z") if at.get("z") is not None else at.get("y")
            pz = float(pz_raw or 0)
        elif not isinstance(at, (list, tuple)) or len(at) < 2:
            px, pz = 0.0, 0.0
        else:
            px, pz = float(at[0] or 0), float(at[1] or 0)
        next_t = _stamp_terrain(
            next_t,
            kind,
            px,
            pz,
            float(item.get("radius") or 3),
            float(item.get("height") or 1.2),
        )
    return next_t


def empty_anim(fps: int = DEFAULT_FPS, duration_sec: float = DEFAULT_DURATION) -> dict[str, Any]:
    frames = max(1, int(round(float(fps) * float(duration_sec))))
    cam = default_camera()
    tracks = []
    for ch, val in (
        ("cam.x", cam["pos"]["x"]),
        ("cam.y", cam["pos"]["y"]),
        ("cam.z", cam["pos"]["z"]),
        ("tgt.x", cam["target"]["x"]),
        ("tgt.y", cam["target"]["y"]),
        ("tgt.z", cam["target"]["z"]),
        ("fov", cam["fov"]),
    ):
        tracks.append(
            {
                "target": "@camera",
                "channel": ch,
                "keys": [{"frame": 0, "value": val, "ease": "bezier"}],
            }
        )
    return {"fps": int(fps), "startFrame": 0, "endFrame": frames, "tracks": tracks}


def default_node_payload() -> dict[str, Any]:
    anim = empty_anim()
    return {
        "label": "白模运镜",
        "scene": empty_scene(),
        "anim": anim,
        "durationSec": DEFAULT_DURATION,
        "fps": DEFAULT_FPS,
        "ratio": "16:9",
        "resolution": "720p",
        "promptText": REF_PROMPT,
        "prompt": REF_PROMPT,
        "mediaKind": "video",
    }


def _describe(boxes: list[dict[str, Any]], keys: list[dict[str, Any]]) -> str:
    n = len(boxes)
    if keys:
        a = keys[0]
        b = keys[-1]
        path = (
            f"镜头从 ({a['pos']['x']:.1f},{a['pos']['y']:.1f},{a['pos']['z']:.1f}) "
            f"到 ({b['pos']['x']:.1f},{b['pos']['y']:.1f},{b['pos']['z']:.1f})。"
        )
    else:
        path = "镜头看向场景中心。"
    return f"灰盒 previz，{n} 个体块。{path}{REF_PROMPT}"


def compile_wm_dsl(dsl: Any) -> dict[str, Any]:
    if isinstance(dsl, str):
        import json

        try:
            dsl = json.loads(dsl)
        except json.JSONDecodeError as exc:
            raise ValueError(f"sceneDsl 不是合法 JSON: {exc}") from exc
    if not isinstance(dsl, dict):
        raise ValueError("sceneDsl 必须是对象")
    units = str(dsl.get("units") or "m").strip().lower()
    if units and units not in {"m", "meter", "metres", "meters"}:
        raise ValueError("sceneDsl.units 仅支持 m")

    raw_cam = dsl.get("camera")
    cam_spec: dict[str, Any] = raw_cam if isinstance(raw_cam, dict) else {}
    fps = int(_num(cam_spec.get("fps") if cam_spec.get("fps") is not None else DEFAULT_FPS, "camera.fps"))
    if fps < 12 or fps > 60:
        raise ValueError("camera.fps 须在 12–60")
    duration = _num(
        cam_spec.get("durationSec") if cam_spec.get("durationSec") is not None else DEFAULT_DURATION,
        "camera.durationSec",
    )
    if duration < 1 or duration > 60:
        raise ValueError("camera.durationSec 须在 1–60")
    frames = max(1, int(round(fps * duration)))

    raw_terrain = dsl.get("terrain")
    terrain_spec: dict[str, Any] = raw_terrain if isinstance(raw_terrain, dict) else {}
    terrain_size = float(terrain_spec.get("size") or TERRAIN_SIZE)
    terrain = default_terrain(terrain_size, TERRAIN_SEGMENTS)
    stamps = terrain_spec.get("stamps")
    if isinstance(stamps, list) and stamps:
        terrain = apply_terrain_stamps(terrain, stamps)

    boxes: list[dict[str, Any]] = []
    raw_objects = dsl.get("objects")
    if raw_objects is None:
        raw_objects = []
    if not isinstance(raw_objects, list):
        raise ValueError("objects 须为数组")
    used: set[str] = set()
    for i, obj in enumerate(raw_objects):
        if not isinstance(obj, dict):
            raise ValueError(f"objects[{i}] 须为对象")
        oid = str(obj.get("id") or f"obj{i + 1}").strip()
        if not oid:
            raise ValueError(f"objects[{i}].id 不能为空")
        if oid in used:
            raise ValueError(f"重复 id: {oid}")
        used.add(oid)
        at = _vec3(obj.get("at"), f"objects[{i}].at", (0.0, 0.0, 0.0))
        yaw_deg = _num(obj.get("yaw") or 0, f"objects[{i}].yaw")
        yaw = yaw_deg * 3.141592653589793 / 180.0
        fig = obj.get("figure")
        prim = obj.get("prim")
        if fig:
            fid = resolve_figure_id(str(fig))
            sx, sy, sz = FIGURE_PROXY[fid]
            size = _clamp_size({"x": sx, "y": sy, "z": sz}, f"objects[{i}].size")
            if obj.get("size") is not None:
                size = _clamp_size(_vec3(obj.get("size"), f"objects[{i}].size"), f"objects[{i}].size")
            hy = _terrain_height(terrain, at["x"], at["z"])
            center = {"x": at["x"], "y": at["y"] + hy + size["y"] / 2, "z": at["z"]}
            boxes.append(
                {
                    "id": oid,
                    "c": center,
                    "s": size,
                    "ry": yaw,
                    "kind": "capsule" if fid.startswith("human-") else "box",
                    "figure": fid,
                    "group": oid,
                    "tone": 1,
                }
            )
            continue
        kind = str(prim or "box").strip()
        if kind not in WM_PRIMS:
            raise ValueError(f"objects[{i}].prim 未知: {kind}")
        dx, dy, dz = PRIM_SIZE[kind]
        size = _clamp_size(
            _vec3(obj.get("size"), f"objects[{i}].size", (dx, dy, dz)),
            f"objects[{i}].size",
        )
        hy = _terrain_height(terrain, at["x"], at["z"])
        center = {"x": at["x"], "y": at["y"] + hy + size["y"] / 2, "z": at["z"]}
        body: dict[str, Any] = {
            "id": oid,
            "c": center,
            "s": size,
            "ry": yaw,
            "tone": 1,
        }
        if kind != "box":
            body["kind"] = kind
        boxes.append(body)

    raw_keys = cam_spec.get("keys")
    keys_raw: list[Any] = raw_keys if isinstance(raw_keys, list) else []
    parsed_keys: list[dict[str, Any]] = []
    for i, key in enumerate(keys_raw):
        if not isinstance(key, dict):
            raise ValueError(f"camera.keys[{i}] 须为对象")
        t = _num(key.get("t") if key.get("t") is not None else (i / max(1, len(keys_raw) - 1)), f"camera.keys[{i}].t")
        if t < 0 or t > 1:
            raise ValueError(f"camera.keys[{i}].t 须在 0–1")
        parsed_keys.append(
            {
                "t": t,
                "pos": _vec3(key.get("pos"), f"camera.keys[{i}].pos", DEFAULT_CAM_POS),
                "look": _vec3(key.get("look"), f"camera.keys[{i}].look", DEFAULT_CAM_LOOK),
                "fov": _num(key.get("fov") if key.get("fov") is not None else DEFAULT_FOV, f"camera.keys[{i}].fov"),
            }
        )
    parsed_keys.sort(key=lambda k: k["t"])
    if not parsed_keys:
        parsed_keys = [
            {"t": 0.0, "pos": _vec3(None, "pos", DEFAULT_CAM_POS), "look": _vec3(None, "look", DEFAULT_CAM_LOOK), "fov": DEFAULT_FOV},
            {"t": 1.0, "pos": _vec3(None, "pos", DEFAULT_CAM_POS), "look": _vec3(None, "look", DEFAULT_CAM_LOOK), "fov": DEFAULT_FOV},
        ]

    def _track(channel: str, values: list[tuple[int, float]]) -> dict[str, Any]:
        return {
            "target": "@camera",
            "channel": channel,
            "keys": [{"frame": fr, "value": val, "ease": "bezier"} for fr, val in values],
        }

    def frame_at(t: float) -> int:
        return int(round(t * frames))

    tracks = [
        _track("cam.x", [(frame_at(k["t"]), k["pos"]["x"]) for k in parsed_keys]),
        _track("cam.y", [(frame_at(k["t"]), k["pos"]["y"]) for k in parsed_keys]),
        _track("cam.z", [(frame_at(k["t"]), k["pos"]["z"]) for k in parsed_keys]),
        _track("tgt.x", [(frame_at(k["t"]), k["look"]["x"]) for k in parsed_keys]),
        _track("tgt.y", [(frame_at(k["t"]), k["look"]["y"]) for k in parsed_keys]),
        _track("tgt.z", [(frame_at(k["t"]), k["look"]["z"]) for k in parsed_keys]),
        _track("fov", [(frame_at(k["t"]), k["fov"]) for k in parsed_keys]),
    ]

    prompt = _describe(boxes, parsed_keys)
    return {
        "scene": {"boxes": boxes, "ground": DEFAULT_GROUND, "grid": True, "terrain": terrain},
        "anim": {"fps": fps, "startFrame": 0, "endFrame": frames, "tracks": tracks},
        "durationSec": duration,
        "fps": fps,
        "promptText": prompt,
        "objectCount": len(boxes),
    }
