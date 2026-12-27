"""Debug: check if the missing file exists on disk and understand resolve_asset."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
DATA_ROOT = Path(r"D:\DesktopAgent\data\extensions\fashion_studio")

# 1. Check if the file exists anywhere in the plugin data dir
target_files = [
    "局部截取_20260905_230620.png",
    "局部截取_20260905_230620.compressed.jpg",
]
print("=== FILE EXISTENCE CHECK ===")
for subdir in ["uploads", "files", "."]:
    for fname in target_files:
        p = DATA_ROOT / subdir / fname
        exists = p.is_file()
        print(f"  {p} => {'EXISTS' if exists else 'MISSING'}")

# 2. Search assets by filename
print("\n=== DB SEARCH BY FILENAME ===")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()
for fname in target_files:
    cur.execute("SELECT id, filename, file_path, deleted_at FROM ext_fs_assets WHERE filename = ?", (fname,))
    rows = cur.fetchall()
    print(f"  filename='{fname}': {rows if rows else 'NOT IN DB'}")

# 3. Check resolve_asset implementation
print("\n=== RESOLVE_ASSET IN comfy_generate.py ===")
gen_path = Path(r"D:\DesktopAgent\extensions\user\fashion_studio\comfy_generate.py")
content = gen_path.read_text(encoding="utf-8")
# find resolve_asset definition
import re
for m in re.finditer(r'def\s+resolve_asset|resolve_asset\s*=', content):
    start = max(0, m.start() - 100)
    end = min(len(content), m.end() + 400)
    print(f"  ...{content[start:end]}...")
    print()

conn.close()
