"""Debug: find correct table names and dump ComfyUI node + mediaInput data."""
import sqlite3, json
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row

# List all tables
print("=== Tables ===")
tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
for t in tables:
    name = t["name"]
    cols = conn.execute("PRAGMA table_info(%s)" % name).fetchall()
    col_names = [c["name"] for c in cols]
    print("  %s: %s" % (name, col_names))

conn.close()
print("\n[OK] done")
