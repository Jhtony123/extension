-- 视觉素材图鉴：素材卡 + 混搭方案
-- library 三库：风格库（图片/AIGC 画风）、动效库（HTML 动效）、白模库（白模动作骨架）
CREATE TABLE IF NOT EXISTS ext_visual_library_cards (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  name_en TEXT NOT NULL DEFAULT '',
  library TEXT NOT NULL DEFAULT '风格库',
  category TEXT NOT NULL DEFAULT '风格',
  preview_html TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  prompt_snippet TEXT NOT NULL DEFAULT '',
  media_path TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  UNIQUE (category, name)
);

-- 卡片关联文件：一律复制进插件 uploads/（不依赖 PC 原路径）
CREATE TABLE IF NOT EXISTS ext_visual_library_files (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  card_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  url TEXT NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_vl_files_card ON ext_visual_library_files (card_id);

CREATE TABLE IF NOT EXISTS ext_visual_library_mixes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  card_ids TEXT NOT NULL DEFAULT '[]',
  brief TEXT NOT NULL DEFAULT '',
  result_prompt TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
