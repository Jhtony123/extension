"""视觉素材图鉴 — 作业入口：初始化示例图鉴（幂等）。

run(*, progress, params=None, ctx=None) -> dict
把视频《做视频包装如何建立自己的视觉素材参考图鉴》中的方法论
预置为示例素材卡；已存在的卡不覆盖（保护用户/AI 的修改）。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

from storage import CARDS_TABLE, write_connection  # noqa: E402

LIBRARY_BY_CATEGORY = {
    "视频类型": "风格库",
    "带货视频": "风格库",
    "风格": "风格库", "运镜": "风格库", "光照": "风格库", "配色": "风格库",
    "构图": "风格库", "字体": "风格库",
    "动效": "动效库", "转场": "动效库", "节奏": "动效库",
    "其他": "风格库",
}

SEED_CARDS = [
    {"name": "双重曝光", "name_en": "Double Exposure", "category": "风格",
     "tags": "叠影,回忆,情绪,摄影技法",
     "description": "同一张底片曝光两次，让两个画面半透明地叠在一起；适合人像叠影、回忆与情绪表达。",
     "prompt_snippet": "double exposure photography, two semi-transparent images overlaid on one frame, silhouette of a person blended with landscape, dreamy memory mood",
     "source": "视频·一页枝鸥 视觉素材参考图鉴"},
    {"name": "1860年代复古摄影", "name_en": "1860s Vintage Photography", "category": "风格",
     "tags": "复古,历史,颗粒,暖黄",
     "description": "19世纪60年代摄影风格：湿版质感、暖黄色调、强颗粒与暗角，适合历史与怀旧题材。",
     "prompt_snippet": "1860s wet plate collodion photograph, sepia warm tone, heavy film grain, vignette, antique portrait style",
     "source": "视频·一页枝鸥 视觉素材参考图鉴"},
    {"name": "柔焦", "name_en": "Soft Focus", "category": "风格",
     "tags": "朦胧,情感,19世纪,滤镜",
     "description": "19世纪后期摄影常用手法，柔焦滤镜让画面呈朦胧感，常用于情感氛围。",
     "prompt_snippet": "soft focus lens effect, hazy glow around highlights, gentle diffusion filter, romantic painterly atmosphere",
     "source": "视频·一页枝鸥 视觉素材参考图鉴"},
    {"name": "积木世界", "name_en": "Lego / Brick World", "category": "风格",
     "tags": "乐高,手工感,创意,微缩",
     "description": "乐高积木化的场景与材质：手工感、微缩摄影光影，适合创意与儿童向内容。",
     "prompt_snippet": "entire scene built from lego bricks, miniature diorama, warm sunlight through window, tilt-shift macro photography",
     "source": "视频·一页枝鸥 视觉素材参考图鉴"},
    {"name": "滑动变焦", "name_en": "Dolly Zoom", "category": "运镜",
     "tags": "希区柯克,空间扭曲,悬疑,紧张",
     "description": "机位移动与焦距反向变化同时进行，主体大小不变而背景空间被压缩/拉伸，制造眩晕与紧张感。",
     "prompt_snippet": "dolly zoom (vertigo effect), camera moves forward while zooming out, background stretches dramatically, subject stays same size, suspenseful",
     "source": "视频·motion-prompt 192种电影运镜光照打法"},
    {"name": "焦点转移", "name_en": "Rack Focus", "category": "运镜",
     "tags": "视线引导,叙事,景深",
     "description": "焦点从前景物体转移到背景（或反向），引导观众视线，适合叙事过渡。",
     "prompt_snippet": "rack focus shot, focus shifts smoothly from foreground subject to background, shallow depth of field, cinematic narrative transition",
     "source": "视频·motion-prompt 192种电影运镜光照打法"},
    {"name": "轮廓光", "name_en": "Rim Light", "category": "光照",
     "tags": "逆光,勾边,立体,氛围",
     "description": "从主体背后打光勾出轮廓边缘，让主体从背景中剥离，增强立体感与氛围。",
     "prompt_snippet": "strong rim lighting from behind the subject, glowing edge outline separating subject from dark background, dramatic atmosphere",
     "source": "视频·motion-prompt 192种电影运镜光照打法"},
    {"name": "弹入", "name_en": "Pop-in", "category": "动效",
     "tags": "标题,弹性,入场,缩放",
     "description": "元素带轻微过冲缩放从画面外弹入，适合标题与重点信息的入场。",
     "prompt_snippet": "pop-in motion, element scales from 0 to 110% then settles to 100% with elastic overshoot easing, playful title entrance",
     "source": "视频·动效库示例"},
    {"name": "过冲回弹", "name_en": "Overshoot", "category": "动效",
     "tags": "节奏,张力,弹性,定格",
     "description": "快速运动越过目标位置后回弹定格，制造动态张力，适合快节奏片段。",
     "prompt_snippet": "overshoot animation, fast movement passes target then springs back and locks, snappy energetic rhythm",
     "source": "视频·动效库示例"},
    {"name": "故障艺术", "name_en": "Glitch", "category": "转场",
     "tags": "科技感,失真,像素错位,紧张",
     "description": "画面短暂失真、像素错位与色彩偏移，模拟电子设备故障，适合科技感转场。",
     "prompt_snippet": "digital glitch transition, RGB channel split, pixel displacement and scanline distortion, brief datamosh flicker, cyberpunk tension",
     "source": "视频·一页枝鸥 视觉素材参考图鉴"},
    {"name": "东方红纹样", "name_en": "Oriental Red Pattern", "category": "配色",
     "tags": "中国红,传统纹样,节日,文化",
     "description": "以中国红为主色、传统纹样（云纹/结饰）为装饰元素的配色体系，适合节日与文化类视频。",
     "prompt_snippet": "vermillion chinese red palette, traditional cloud and knot patterns as decorative motifs, festive oriental design",
     "source": "视频·自己的色彩 示例"},
    {"name": "白模化动效基底", "name_en": "Whitemodel Motion Base", "category": "节奏",
     "tags": "标准化,可组合,动作骨架",
     "description": "把动效拆成标准化的动作骨架（白模），确保不同动效可无缝拼接混搭；先定节奏骨架再套风格。",
     "prompt_snippet": "neutral gray whitemodel animation blocking, clean motion skeleton with clear keyframe timing, style-agnostic base for compositing",
     "source": "视频·动效库白模化方法论"},
]


def run(
    *,
    progress: Callable[[int, str], None],
    params: dict[str, Any] | None = None,
    ctx: dict[str, Any] | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    _ = params, ctx, kwargs
    progress(10, "初始化素材库结构")
    inserted = 0
    with write_connection() as conn:
        total = len(SEED_CARDS)
        for i, card in enumerate(SEED_CARDS, 1):
            exists = conn.execute(
                f"SELECT 1 FROM {CARDS_TABLE} WHERE category = ? AND name = ?",
                (card["category"], card["name"]),
            ).fetchone()
            if not exists:
                conn.execute(
                    f"INSERT INTO {CARDS_TABLE} (name, name_en, library, category, tags, description, prompt_snippet, media_path, source) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)",
                    (card["name"], card["name_en"],
                     LIBRARY_BY_CATEGORY.get(card["category"], "风格库"),
                     card["category"], card["tags"],
                     card["description"], card["prompt_snippet"], card["source"]),
                )
                inserted += 1
            progress(10 + int(85 * i / total), f"收录示例卡 {i}/{total}")
    progress(100, "完成")
    return {
        "ok": True,
        "status": "success",
        "message": f"示例图鉴就绪：新增 {inserted} 张，已存在 {len(SEED_CARDS) - inserted} 张（未覆盖）",
        "row_count": inserted,
        "tables": [CARDS_TABLE],
    }
