"""Check canvas data in plugin.db — find canvas 001 and inspect nodes for batchLook/batchMultiLook."""
import sqlite3
import json
import os

db = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row

tables = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
).fetchall()]
print("tables:", tables)
print()

# Find canvas-related tables
for t in tables:
    if "canvas" in t.lower() or "flow" in t.lower() or "graph" in t.lower():
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()]
        print(f"=== {t} === cols: {cols}")
        rows = conn.execute(f"SELECT * FROM {t} ORDER BY ROWID LIMIT 10").fetchall()
        print(f"  rows: {len(rows)}")
        for r in rows:
            d = dict(r)
            for k, v in list(d.items()):
                if isinstance(v, str) and len(v) > 300:
                    d[k] = v[:300] + "..."
            print(json.dumps(d, ensure_ascii=False))
        print()

# Also check if there's a meta table with canvas info
for t in tables:
    if "meta" in t.lower() or "kv" in t.lower() or "setting" in t.lower():
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({t})").fetchall()]
        print(f"=== {t} === cols: {cols}")
        rows = conn.execute(
            f"SELECT * FROM {t} WHERE key LIKE '%canvas%' OR key LIKE '%flow%' OR key LIKE '%graph%' LIMIT 10"
        ).fetchall()
        for r in rows:
            d = dict(r)
            for k, v in list(d.items()):
                if isinstance(v, str) and len(v) > 500:
                    d[k] = v[:500] + "..."
            print(json.dumps(d, ensure_ascii=False))
        print()

conn.close()
print("[OK] Done")
