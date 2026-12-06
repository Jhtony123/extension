# 视觉素材图鉴

- id: `visual_library`
- scaffold template: `multi_table`
- activate: `/ext:visual_library`
- entry: `run.py` → `run(*, progress, params, ctx)`

## 多表约定

- Schema：`schema.sql`（`ext_visual_library_metrics` / `_events`）
- 写入：`storage.upsert_row(table, values, unique_keys=[...])`
- 增表：改 `schema.sql` + `storage.ALLOWED_TABLES`

重复同步应对齐 `unique_keys` 做增量覆盖。边界见 `sop-capability-boundary.md`。
