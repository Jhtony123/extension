CREATE TABLE IF NOT EXISTS ext_talk_studio_projects (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '',
  source_text TEXT NOT NULL DEFAULT '',
  source_url TEXT NOT NULL DEFAULT '',
  copy_text TEXT NOT NULL DEFAULT '',
  title_text TEXT NOT NULL DEFAULT '',
  topics TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'draft',
  voice_id TEXT NOT NULL DEFAULT '',
  avatar_id INTEGER,
  audio_file TEXT NOT NULL DEFAULT '',
  audio_duration REAL NOT NULL DEFAULT 0,
  video_file TEXT NOT NULL DEFAULT '',
  video_status TEXT NOT NULL DEFAULT '',
  video_task_id TEXT NOT NULL DEFAULT '',
  cover_file TEXT NOT NULL DEFAULT '',
  subtitle_file TEXT NOT NULL DEFAULT '',
  subtitle_json TEXT NOT NULL DEFAULT '',
  edit_file TEXT NOT NULL DEFAULT '',
  edit_style TEXT NOT NULL DEFAULT '',
  bgm_material_id TEXT NOT NULL DEFAULT '',
  jy_export TEXT NOT NULL DEFAULT '',
  video_chunks TEXT NOT NULL DEFAULT '',
  tts_rate TEXT NOT NULL DEFAULT '',
  tts_tone TEXT NOT NULL DEFAULT '',
  tts_model TEXT NOT NULL DEFAULT '',
  video_prompt_extra TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_voices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL DEFAULT '',
  voice_id TEXT NOT NULL DEFAULT '',
  model TEXT NOT NULL DEFAULT 'cosyvoice-v3.5-plus',
  ref_audio TEXT NOT NULL DEFAULT '',
  ref_text TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'ready',
  is_default INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_avatars (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL DEFAULT '',
  image_file TEXT NOT NULL DEFAULT '',
  prompt TEXT NOT NULL DEFAULT '',
  width INTEGER NOT NULL DEFAULT 512,
  height INTEGER NOT NULL DEFAULT 768,
  is_default INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER,
  step TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'running',
  message TEXT NOT NULL DEFAULT '',
  external_id TEXT NOT NULL DEFAULT '',
  result_json TEXT NOT NULL DEFAULT '',
  started_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  finished_at TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_materials (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'image',
  name TEXT NOT NULL DEFAULT '',
  file_name TEXT NOT NULL DEFAULT '',
  size INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_outputs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  kind TEXT NOT NULL DEFAULT 'avatar',
  label TEXT NOT NULL DEFAULT '',
  file_name TEXT NOT NULL DEFAULT '',
  source TEXT NOT NULL DEFAULT '',
  duration REAL NOT NULL DEFAULT 0,
  width INTEGER NOT NULL DEFAULT 0,
  height INTEGER NOT NULL DEFAULT 0,
  is_final INTEGER NOT NULL DEFAULT 0,
  meta_json TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

CREATE TABLE IF NOT EXISTS ext_talk_studio_settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);
