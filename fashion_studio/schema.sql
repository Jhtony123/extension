-- fashion_studio: 电商女装 AI 图像工作台
-- 表前缀: ext_fs_

CREATE TABLE IF NOT EXISTS ext_fs_groups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  parent_id INTEGER REFERENCES ext_fs_groups(id),
  sort_order INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ext_fs_assets (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id INTEGER REFERENCES ext_fs_groups(id),
  title TEXT DEFAULT '',
  filename TEXT NOT NULL,
  file_path TEXT NOT NULL,
  thumbnail_path TEXT,
  width INTEGER,
  height INTEGER,
  file_size INTEGER,
  mime_type TEXT,
  media_kind TEXT,
  duration_ms INTEGER,
  codec TEXT,
  -- Free-form source tag (upload / ai_generated / import / media_output /
  -- frame_pair / grid_split / phase4 tool nodeType, …). Do not reintroduce a
  -- tight CHECK — tool/output nodes write values outside the old trio and
  -- SQLite CHECK rejects INSERT (canvas「存入素材库」fails).
  source TEXT,
  ai_metadata TEXT,
  -- copy = bytes under plugin data; link = reference origin_path (no duplicate)
  storage_mode TEXT DEFAULT 'copy',
  origin_path TEXT,
  deleted_at DATETIME,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ext_fs_tags (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS ext_fs_asset_tags (
  asset_id INTEGER REFERENCES ext_fs_assets(id) ON DELETE CASCADE,
  tag_id INTEGER REFERENCES ext_fs_tags(id) ON DELETE CASCADE,
  PRIMARY KEY (asset_id, tag_id)
);

CREATE TABLE IF NOT EXISTS ext_fs_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  module TEXT NOT NULL,
  template_id TEXT,
  input_asset_ids TEXT,
  output_asset_ids TEXT,
  prompt_used TEXT,
  params_json TEXT,
  model_name TEXT,
  status TEXT CHECK(status IN ('pending', 'running', 'done', 'failed')),
  error_message TEXT,
  duration_ms INTEGER,
  provider TEXT,
  external_task_id TEXT,
  local_job_id TEXT,
  canvas_id TEXT,
  canvas_node_id TEXT,
  webapp_id TEXT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 提示词模板分类（T8 对齐）
CREATE TABLE IF NOT EXISTS ext_fs_prompt_categories (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('image', 'video')),
  label_zh TEXT NOT NULL,
  label_en TEXT NOT NULL DEFAULT '',
  description_zh TEXT NOT NULL DEFAULT '',
  description_en TEXT NOT NULL DEFAULT '',
  sort_order INTEGER DEFAULT 0,
  is_builtin INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 提示词模板（兼容旧列 module/name/prompt_template；新列对齐 T8）
CREATE TABLE IF NOT EXISTS ext_fs_prompt_templates (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  builtin_key TEXT UNIQUE,
  kind TEXT NOT NULL DEFAULT 'image',
  category_id TEXT,
  module TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL DEFAULT '',
  title_zh TEXT NOT NULL DEFAULT '',
  title_en TEXT NOT NULL DEFAULT '',
  description_zh TEXT NOT NULL DEFAULT '',
  description_en TEXT NOT NULL DEFAULT '',
  prompt_zh TEXT NOT NULL DEFAULT '',
  prompt_en TEXT NOT NULL DEFAULT '',
  negative_zh TEXT NOT NULL DEFAULT '',
  negative_en TEXT NOT NULL DEFAULT '',
  prompt_template TEXT NOT NULL DEFAULT '',
  tags_json TEXT DEFAULT '[]',
  attachments_json TEXT DEFAULT '[]',
  params_schema TEXT,
  source TEXT NOT NULL DEFAULT 'custom',
  is_builtin INTEGER DEFAULT 0,
  user_modified INTEGER DEFAULT 0,
  is_hidden INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 画布分组
CREATE TABLE IF NOT EXISTS ext_fs_canvas_groups (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  sort_order INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 画布（多画布管理）
CREATE TABLE IF NOT EXISTS ext_fs_canvases (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id INTEGER REFERENCES ext_fs_canvas_groups(id),
  name TEXT NOT NULL DEFAULT '未命名画布',
  flow_json TEXT NOT NULL DEFAULT '{}',
  metadata TEXT DEFAULT '{}',
  thumbnail_path TEXT,
  version INTEGER DEFAULT 1,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- RunningHub 超市（对齐 T8 t8-rh-tools 元数据）
CREATE TABLE IF NOT EXISTS ext_fs_rh_categories (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  sort_order INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ext_fs_rh_apps (
  id TEXT PRIMARY KEY,
  webapp_id TEXT NOT NULL,
  title TEXT NOT NULL DEFAULT '',
  description TEXT NOT NULL DEFAULT '',
  cover_url TEXT NOT NULL DEFAULT '',
  category_id TEXT,
  rh_site TEXT NOT NULL DEFAULT 'cn',
  sort_order INTEGER DEFAULT 0,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
  -- Catalog 扩列（source / timeout_sec / node_info_json / workflow_* / listed）
  -- 旧库靠 storage.migrate_rh_app_schema ALTER，不依赖本 CREATE 重建
);

CREATE INDEX IF NOT EXISTS idx_fs_assets_group ON ext_fs_assets(group_id);
-- idx_fs_assets_media_kind：由 storage.migrate_asset_schema 在 ALTER 补列后创建
-- （旧库 CREATE TABLE IF NOT EXISTS 不会加新列，若索引放在 schema.sql 会阻断整个 executescript）
CREATE INDEX IF NOT EXISTS idx_fs_tasks_status ON ext_fs_tasks(status);
CREATE INDEX IF NOT EXISTS idx_fs_tasks_module ON ext_fs_tasks(module);
CREATE INDEX IF NOT EXISTS idx_fs_canvases_group ON ext_fs_canvases(group_id);
CREATE INDEX IF NOT EXISTS idx_fs_canvases_updated ON ext_fs_canvases(updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_fs_rh_apps_cat ON ext_fs_rh_apps(category_id);
CREATE INDEX IF NOT EXISTS idx_fs_rh_apps_webapp ON ext_fs_rh_apps(webapp_id);
CREATE INDEX IF NOT EXISTS idx_fs_rh_cats_order ON ext_fs_rh_categories(sort_order);

-- 白模场景存档（自定义场景库）：scene_json 存完整 WmScene（含图元/分组）。
CREATE TABLE IF NOT EXISTS ext_fs_wm_scenes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'custom',
  scene_json TEXT NOT NULL DEFAULT '{}',
  box_count INTEGER DEFAULT 0,
  note TEXT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_fs_wm_scenes_kind ON ext_fs_wm_scenes(kind);
CREATE INDEX IF NOT EXISTS idx_fs_wm_scenes_updated ON ext_fs_wm_scenes(updated_at DESC);

-- 画布快照（Agent apply_plan 回滚 / 用户还原）
CREATE TABLE IF NOT EXISTS ext_fs_canvas_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  canvas_id INTEGER NOT NULL,
  version INTEGER,
  note TEXT DEFAULT '',
  flow_json TEXT NOT NULL,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_fs_canvas_snap_cid ON ext_fs_canvas_snapshots(canvas_id, id DESC);
