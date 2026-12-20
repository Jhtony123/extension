"""Remotion 精剪引擎（talk_studio 第 6 步「成片剪辑」）。

用 Remotion（React 逐帧渲染）把「数字人视频 + 逐句字幕 + 顶部标题 + 收尾大字 + 配图空镜 + BGM」合成一条精剪成片。
纯代码合成，不依赖剪映 / 剪映 MCP。

- 运行时：插件目录 `remotion/`（package.json + src/index.ts + src/Root.tsx + src/Main.tsx）
- 首次使用若缺 node_modules → 自动 `npm install`
- 渲染时把素材复制进 `<workdir>/public/`（input.mp4 / shot_*.jpg / bgm.*），props 写到 `<workdir>/props.json`，
  调 `node node_modules/@remotion/cli/remotion-cli.js render src/index.ts Main <out>`，
  浏览器用本机 Edge / Chrome（`--browser-executable`），不额外下载 Chrome Headless Shell。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PROJECT = HERE / "remotion"
CLI_JS = PROJECT / "node_modules" / "@remotion" / "cli" / "remotion-cli.js"

_BROWSERS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files\Chromium\Application\chrome.exe",
)


def node_paths() -> tuple[str, str]:
    """捆绑 node（<DesktopAgent>/runtime/node/node.exe）；找不到就退回 PATH。"""
    base = HERE.parents[2] / "runtime" / "node"
    node = base / "node.exe"
    npm = base / "npm.cmd"
    return (str(node) if node.is_file() else "node", str(npm) if npm.is_file() else "npm")


def browser_executable() -> str:
    env = str(os.environ.get("REMOTION_BROWSER_EXECUTABLE", "") or "").strip()
    if env and Path(env).is_file():
        return env
    for p in _BROWSERS:
        if Path(p).is_file():
            return p
    return ""


def runtime_status() -> dict[str, Any]:
    return {
        "project": str(PROJECT),
        "installed": CLI_JS.is_file(),
        "node_modules": (PROJECT / "node_modules").is_dir(),
        "browser": browser_executable(),
    }


def ensure_runtime(timeout: int = 900) -> None:
    """首次使用：装 Remotion 依赖（node_modules 里没有 @remotion/cli 时 npm install）。"""
    if CLI_JS.is_file():
        return
    if not (PROJECT / "package.json").is_file():
        raise RuntimeError(f"缺少 Remotion 工程目录：{PROJECT}")
    node, npm = node_paths()
    r = subprocess.run(
        [npm, "install", "--no-audit", "--no-fund", "--loglevel=error"],
        cwd=str(PROJECT), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
    )
    if not CLI_JS.is_file():
        raise RuntimeError("Remotion 依赖安装失败：" + ((r.stderr or r.stdout or "")[-400:]))


def _num(v: Any, default: float) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def render(
    *,
    video: Path,
    out_path: Path,
    workdir: Path,
    width: int,
    height: int,
    fps: int,
    duration: float,
    subs: list[dict[str, Any]],
    title: str = "",
    ending: str = "",
    ending_start: float | None = None,
    shots: list[dict[str, Any]] | None = None,
    bgm: Path | None = None,
    bgm_volume: float = 0.12,
    style: dict[str, Any] | None = None,
    accent: str = "#ffe14d",
    crf: int = 20,
    concurrency: int = 0,
    timeout: int = 1800,
) -> Path:
    """渲染一条 Remotion 精剪成片到 out_path（调用方负责先写临时文件再 os.replace）。

    subs: [{"start": 秒, "end": 秒, "text": str}]
    shots: [{"file": Path, "start": 秒, "end": 秒}]
    style: 字幕/标题样式（同 edit_style：font/sub_size/sub_color/sub_outline_color/sub_outline_w/sub_y/
           title_size/title_color/title_outline_color/title_y，额外 ending_size）
    """
    ensure_runtime()
    st = style or {}
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    pub = workdir / "public"
    if pub.exists():
        shutil.rmtree(pub, ignore_errors=True)
    pub.mkdir(parents=True, exist_ok=True)

    # 1) 素材进 public/（staticFile 只能读 public 目录）
    shutil.copyfile(video, pub / "input.mp4")

    shot_props: list[dict[str, Any]] = []
    for i, s in enumerate(shots or []):
        fp = Path(str(s.get("file") or ""))
        if not fp.is_file():
            continue
        ext = fp.suffix.lower() or ".jpg"
        name = f"shot_{i:02d}{ext}"
        shutil.copyfile(fp, pub / name)
        shot_props.append({
            "src": name,
            "start": round(_num(s.get("start"), 0.0), 3),
            "end": round(_num(s.get("end"), 0.0), 3),
        })

    bgm_name: str | None = None
    if bgm is not None and Path(bgm).is_file():
        ext = Path(bgm).suffix.lower() or ".mp3"
        bgm_name = f"bgm{ext}"
        shutil.copyfile(bgm, pub / bgm_name)

    sub_props = [
        {"start": round(_num(x.get("start"), 0.0), 3), "end": round(_num(x.get("end"), 0.0), 3), "text": str(x.get("text") or "")}
        for x in (subs or [])
        if str(x.get("text") or "").strip() and _num(x.get("end"), 0.0) > _num(x.get("start"), 0.0)
    ]

    dur_frames = max(1, int(round(float(duration) * int(fps))))

    props = {
        "videoSrc": "input.mp4",
        "fps": int(fps),
        "width": int(width),
        "height": int(height),
        "durationInFrames": dur_frames,
        "subs": sub_props,
        "title": str(title or ""),
        "ending": str(ending or ""),
        "endingStart": None if ending_start is None else round(float(ending_start), 3),
        "shots": shot_props,
        "bgm": bgm_name,
        "bgmVolume": float(bgm_volume),
        "accent": accent,
        "style": {
            "font": str(st.get("font") or "Microsoft YaHei"),
            "subSize": int(_num(st.get("sub_size"), 58)),
            "subColor": str(st.get("sub_color") or "#ffffff"),
            "subOutline": str(st.get("sub_outline_color") or "#000000"),
            "subOutlineW": float(_num(st.get("sub_outline_w"), 3.0)),
            "subY": float(_num(st.get("sub_y"), 72.0)),
            "titleSize": int(_num(st.get("title_size"), 70)),
            "titleColor": str(st.get("title_color") or "#ffe14d"),
            "titleOutline": str(st.get("title_outline_color") or "#000000"),
            "titleY": float(_num(st.get("title_y"), 15.0)),
            "endingSize": int(_num(st.get("ending_size"), 160)),
        },
    }
    props_path = workdir / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")

    # 2) 调 Remotion CLI 渲染
    node, _ = node_paths()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        node, str(CLI_JS), "render", "src/index.ts", "Main", str(out_path),
        f"--props={props_path}",
        f"--public-dir={pub}",
        "--codec=h264",
        f"--crf={int(crf or 20)}",
        "--pixel-format=yuv420p",
        "--overwrite",
        "--log=error",
    ]
    b = browser_executable()
    if b:
        cmd.append(f"--browser-executable={b}")
    if concurrency and int(concurrency) > 0:
        cmd.append(f"--concurrency={int(concurrency)}")

    env = dict(os.environ)
    env.setdefault("REMOTION_DISABLE_TELEMETRY", "1")
    r = subprocess.run(
        cmd, cwd=str(PROJECT), capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=timeout, env=env,
    )
    if r.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
        tail = ((r.stderr or "") + "\n" + (r.stdout or "")).strip()[-600:]
        raise RuntimeError("Remotion 渲染失败：" + tail)
    return out_path
