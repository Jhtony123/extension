"""Clean ComfyUI supermarket dirty data:
1. Fix 379c12a6 row: source->comfyui, set workflow_relpath+hash, listed=1
2. Delete 3 draft rows (listed=0, webapp_id=comfy:draft)
3. Delete orphan workflow files on disk
4. Backup DB first
"""
import sqlite3
import json
import os
import shutil
import hashlib

DATA_ROOT = r"D:\DesktopAgent\data\extensions\fashion_studio"
DB = os.path.join(DATA_ROOT, "plugin.db")
WF_DIR = os.path.join(DATA_ROOT, "comfy_workflows")


def main():
    # 0. Backup DB
    bak = DB + ".bak_dirty"
    shutil.copy2(DB, bak)
    print("[OK] DB backup:", bak)

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    # 1. Fix 379c12a6
    wf_relpath = "comfy_workflows/379c12a6-ba3a-4e79-9c41-290f853660c2.json"
    full_path = os.path.join(DATA_ROOT, wf_relpath)
    raw = open(full_path, "rb").read()
    digest = hashlib.sha256(raw).hexdigest()

    conn.execute(
        """
        UPDATE ext_fs_rh_apps SET
            source = 'comfyui',
            workflow_relpath = ?,
            workflow_file_hash = ?,
            listed = 1,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = '379c12a6-ba3a-4e79-9c41-290f853660c2'
        """,
        (wf_relpath, digest),
    )
    print("[OK] Fixed 379c12a6: source->comfyui, relpath+hash set, listed=1")

    # 2. Delete 3 draft rows
    draft_ids = [
        "19390e52-fb70-4e80-a0c5-ed2a3e33e0e0",
        "d742878d-1125-4991-9e8c-da086844f008",
        "de6c52b1-3557-4894-906e-2bad398d112c",
    ]
    for did in draft_ids:
        conn.execute("DELETE FROM ext_fs_rh_apps WHERE id = ?", (did,))
        print(f"[OK] Deleted draft row: {did}")

    conn.commit()

    # 3. Delete orphan workflow files on disk
    db_rows = conn.execute("SELECT id, workflow_relpath FROM ext_fs_rh_apps").fetchall()
    referenced = set()
    for r in db_rows:
        rel = str(r["workflow_relpath"] or "").strip()
        if rel:
            referenced.add(os.path.basename(rel))

    disk_files = [f for f in os.listdir(WF_DIR) if f.endswith(".json")]
    deleted_count = 0
    for f in sorted(disk_files):
        if f not in referenced:
            fp = os.path.join(WF_DIR, f)
            os.remove(fp)
            deleted_count += 1
            print(f"[OK] Deleted orphan file: {f}")
    print(f"[OK] Orphan files deleted: {deleted_count}")

    # 4. Final state
    print()
    print("=== FINAL DB STATE ===")
    rows = conn.execute(
        """
        SELECT id, webapp_id, title, source, listed, category_id, workflow_relpath
        FROM ext_fs_rh_apps ORDER BY sort_order
        """
    ).fetchall()
    for r in rows:
        print(json.dumps(dict(r), ensure_ascii=False))

    print()
    print("=== DISK FILES ===")
    for f in sorted(os.listdir(WF_DIR)):
        print(f"  {f}  ({os.path.getsize(os.path.join(WF_DIR, f))} bytes)")

    conn.close()
    print()
    print("[OK] Cleanup complete")


if __name__ == "__main__":
    main()
