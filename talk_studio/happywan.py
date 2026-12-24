"""RunningHub AI 应用 · HappyWan 标准参考生视频（2136051583078191106）口播数字人。

应用节点（apiCallDemo 返回的 nodeId / fieldName）：
  2  LoadImage            图01  参考图（人物）
  6  LoadAudio            音频01 参考音频（配音切片：音色 + 口播内容）
  8  PrimitiveStringMultiline 提示词（导演稿格式：生成目标/人物锁定/场景锁定/质感/时间轴/声音设计/约束）
  1  RH_AlibabaHappywanStandardReferenceToVideo  duration / resolution / aspectRatio / referenceTaskType / outputFormat / watermark / skip_error
  100 PrimitiveBoolean   提示词补全
  101 PrimitiveBoolean   生成原声
"""
from __future__ import annotations

import re
from typing import Any

APP_ID = "2136051583078191106"
RESOLUTIONS = ("480p", "720p", "1080p")
DUR_OPTIONS = [str(x) for x in range(2, 46)]
ASPECT_MAP = {
    "9:16": "9:16", "16:9": "16:9", "1:1": "1:1", "3:4": "3:4", "4:3": "4:3", "21:9": "21:9",
}

_MARK_RE = re.compile(r"【[^】]{0,12}】")


def clean_dialogue(text: str) -> str:
    return _MARK_RE.sub("", str(text or "")).strip().replace("\n", " ")


def duration_opt(sec: float) -> str:
    """把秒数落到应用可选的整数时长（2~45 的字符串）。"""
    need = int(float(sec or 0) + 0.999)
    need = max(2, min(45, need))
    return str(need)


def aspect_of(rh_aspect: str) -> str:
    s = str(rh_aspect or "").strip()
    for k, v in ASPECT_MAP.items():
        if s.startswith(k):
            return v
    return "9:16"


def build_prompt(*, duration: float, dialogue: str, scene: str = "", action: str = "",
                 subject: str = "", title: str = "") -> str:
    """按应用示例的「导演稿」格式写提示词（单镜口播）。"""
    dur = max(1.0, float(duration or 10.0))
    who = (subject or "").strip() or "图1 的人物：五官、发型、服装与配饰完全沿用图1，每张人物卡只取一个主体。"
    place = (scene or "").strip() or "沿用图1 人物身后的室内环境，背景陈设、光线与图1 一致。"
    act = (action or "").strip() or "双手自然交叠放在身前，说话时偶尔抬起手做讲解手势，表情自信放松"
    line = clean_dialogue(dialogue)
    goal = (title or "").strip() or "真人口播短片"
    return (
        "【生成目标】\n"
        f"{dur:.0f} 秒竖屏真人口播，单镜。{goal}。\n"
        "【人物参考与身份锁定】\n"
        f"{who}\n"
        "【场景参考与空间锁定】\n"
        f"{place}半身中景，平视机位，固定机位，人物居中。\n"
        "【摄影与视觉质感】\n"
        "实拍写实，柔和自然光，面部细节清晰，眼神看镜头，口型与语音严格同步。\n"
        "【完整导演时间轴】\n"
        f"0.00–{dur:.2f}秒｜01｜固定机位半身中景，图1 人物正对镜头自然口播说话，{act}，口型紧贴音频01，全程一个镜头。\n"
        "【声音设计】\n"
        f"人物用音频01 的声音同步说出：\"{line}\" 无配乐，无旁白。\n"
        "【连续性与负向约束】\n"
        "不换脸，不变年龄，不变服装；不切镜；禁止字幕、文字、水印。"
    )


def submit_overrides(*, image_name: str, audio_name: str, prompt: str, duration_opt: str,
                     resolution: str = "720p", aspect: str = "9:16",
                     enhance: bool = False, generate_audio: bool = True) -> dict[str, dict[str, str]]:
    res = resolution if resolution in RESOLUTIONS else "720p"
    return {
        "2": {"image": image_name},
        "6": {"audio": audio_name},
        "8": {"value": prompt},
        "1": {
            "duration": str(duration_opt), "resolution": res, "aspectRatio": aspect,
            "referenceTaskType": "reference", "outputFormat": "mp4",
            "watermark": "false", "skip_error": "false",
        },
        "100": {"value": "true" if enhance else "false"},
        "101": {"value": "true" if generate_audio else "false"},
    }
