"""Check ext_fs_rh_apps rows to confirm Bug2 root cause."""
import sqlite3
import json
import os

db = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
if not os.path.exists(db):
    print("DB not found:", db)
else:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row

    cols = [r[1] for r in conn.execute("PRAGMA table_info(ext_fs_rh_apps)").fetchall()]
    print("columns:", cols)
    print("---")

    # All rows
    rows = conn.execute(
        "SELECT id, webapp_id, title, category_id, source, listed, workflow_relpath "
        "FROM ext_fs_rh_apps ORDER BY id"
    ).fetchall()
    print(f"total rows: {len(rows)}")
    for r in rows:
        print(json.dumps(dict(r), ensure_ascii=False))

    print("=== comfyui rows ===")
    comfy = [r for r in rows if str(dict(r).get("source") or "") == "comfyui"]
    print(f"comfyui count: {len(comfy)}")
    for r in comfy:
        print(json.dumps(dict(r), ensure_ascii=False))

    print("=== listed=0 rows ===")
    unlisted = [r for r in rows if str(dict(r).get("listed") or "1") == "0"]
    print(f"listed=0 count: {len(unlisted)}")
    for r in unlisted:
        print(json.dumps(dict(r), ensure_ascii=False))

    conn.close()
