import glob, sqlite3, json, os

DB = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
con = sqlite3.connect(DB); cur = con.cursor()

print("[ALL TABLES]")
for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
    n = r[0]
    try:
        c = cur.execute("SELECT COUNT(*) FROM %s" % n).fetchone()[0]
    except Exception as e:
        c = "ERR"
    print(f"  {n}: {c}")

print("\n[CANVASES DETAIL]")
cols = [r[1] for r in cur.execute("PRAGMA table_info(ext_fs_canvases)")]
for row in cur.execute("SELECT * FROM ext_fs_canvases"):
    rec = dict(zip(cols, row))
    fj = rec.get("flow_json") or ""
    print(f"  id={rec['id']} name={rec['name']} ver={rec['version']} created={rec['created_at']} updated={rec['updated_at']} flow_len={len(fj)}")
    try:
        j = json.loads(fj)
        print("    flow ok: keys=", list(j.keys()), " nodes=", len(j.get("nodes", [])), " edges=", len(j.get("edges", [])))
        print("    node types=", [n.get("type") for n in j.get("nodes", [])])
    except Exception as e:
        print("    FLOW PARSE ERR:", e, " head=", fj[:200])

print("\n[AUTOINCREMENT / SEQ]")
try:
    for r in cur.execute("SELECT * FROM sqlite_sequence"):
        print("  ", r)
except Exception as e:
    print("  no sqlite_sequence:", e)

print("\n[FREE PAGES / integrity]")
try:
    print("  integrity:", cur.execute("PRAGMA quick_check").fetchone())
    print("  freelist:", cur.execute("PRAGMA freelist_count").fetchone(), "page_count:", cur.execute("PRAGMA page_count").fetchone())
except Exception as e:
    print("  ", e)

print("\n[JOURNAL/WAL FILES]")
for f in glob.glob(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db*"):
    print("  ", f, os.path.getsize(f), os.path.getmtime(f))

print("\n[OTHER DB FILES UNDER data/]")
for f in glob.glob(r"D:\DesktopAgent\data\**\*.db", recursive=True):
    print("  ", f, os.path.getsize(f))
con.close()
