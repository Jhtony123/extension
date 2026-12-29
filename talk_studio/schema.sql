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
  mode TEXT NOT NULL DEFAULT 'monologue',
  script_json TEXT NOT NULL DEFAULT '',
  gen_settings TEXT NOT NULL DEFAULT '',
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
  role TEXT NOT NULL DEFAULT '',
  analysis_json TEXT NOT NULL DEFAULT '',
  width INTEGER NOT NULL DEFAULT 0,
  height INTEGER NOT NULL DEFAULT 0,
  duration REAL NOT NULL DEFAULT 0,
  channel TEXT NOT NULL DEFAULT '',
  voice_id TEXT NOT NULL DEFAULT '',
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

-- v0.23.0 分镜模式：一行 = 一个镜头（生成、重试、排序、拼接的最小单元）
CREATE TABLE IF NOT EXISTS ext_talk_studio_shots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  idx INTEGER NOT NULL DEFAULT 0,
  t0 REAL NOT NULL DEFAULT 0,
  t1 REAL NOT NULL DEFAULT 0,
  scene_no INTEGER NOT NULL DEFAULT 0,
  scene_name TEXT NOT NULL DEFAULT '',
  shot_size TEXT NOT NULL DEFAULT '',
  camera TEXT NOT NULL DEFAULT '',
  action TEXT NOT NULL DEFAULT '',
  evidence TEXT NOT NULL DEFAULT '',
  light TEXT NOT NULL DEFAULT '',
  speaker TEXT NOT NULL DEFAULT '',
  dialogue TEXT NOT NULL DEFAULT '',
  performance TEXT NOT NULL DEFAULT '',
  sfx TEXT NOT NULL DEFAULT '',
  ref_material_ids TEXT NOT NULL DEFAULT '[]',
  ref_voice_material_id TEXT NOT NULL DEFAULT '',
  prompt TEXT NOT NULL DEFAULT '',
  engine TEXT NOT NULL DEFAULT '',
  task_id TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'pending',
  audio_file TEXT NOT NULL DEFAULT '',
  audio_dur REAL NOT NULL DEFAULT 0,
  file_name TEXT NOT NULL DEFAULT '',
  duration REAL NOT NULL DEFAULT 0,
  error TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_talk_studio_shots_project ON ext_talk_studio_shots(project_id, idx);

-- v0.30.0 分镜拆段：一行 = 一个 HappyWan 生成任务（≤30 秒，1~N 个连续镜头）
CREATE TABLE IF NOT EXISTS ext_talk_studio_segs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  project_id INTEGER NOT NULL,
  seg_no INTEGER NOT NULL DEFAULT 0,
  shot_idxs TEXT NOT NULL DEFAULT '[]',
  prompt TEXT NOT NULL DEFAULT '',
  prompt_source TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);
CREATE INDEX IF NOT EXISTS idx_talk_studio_segs_project ON ext_talk_studio_segs(project_id, seg_no);
