import sqlite3, json, os, datetime

BAK = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db.bak_dirty"
print("bak mtime:", datetime.datetime.fromtimestamp(os.path.getmtime(BAK)))
con = sqlite3.connect("file:" + BAK.replace("\\", "/") + "?mode=ro", uri=True)
cur = con.cursor()
cols = [r[1] for r in cur.execute("PRAGMA table_info(ext_fs_canvases)")]
rows = cur.execute("SELECT * FROM ext_fs_canvases").fetchall()
print("bak canvases rowcount:", len(rows))
for row in rows:
    rec = dict(zip(cols, row))
    fj = rec.get("flow_json") or ""
    print(f"  id={rec['id']} name={rec['name']} ver={rec['version']} created={rec['created_at']} updated={rec['updated_at']} flow_len={len(fj)}")
    try:
        j = json.loads(fj)
        print("    flow ok: nodes=", len(j.get("nodes", [])), "types=", [n.get("type") for n in j.get("nodes", [])])
    except Exception as e:
        print("    FLOW PARSE ERR:", e)
con.close()
