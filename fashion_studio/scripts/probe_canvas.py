import glob, sqlite3, json, os

cands = []
for pat in [
    r"D:\DesktopAgent\data\extensions\fashion_studio\**\*.db",
    r"D:\DesktopAgent\extensions\user\fashion_studio\**\*.db",
    r"D:\DesktopAgent\data\**\fashion*studio*.db",
]:
    cands += glob.glob(pat, recursive=True)
cands = sorted(set(cands))
print("[DB CANDIDATES]")
for c in cands:
    print(" ", c, os.path.getsize(c))

for db in cands:
    try:
        con = sqlite3.connect(db)
        cur = con.cursor()
        tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tcanv = [t for t in tables if "canvas" in t.lower()]
        if not tcanv:
            print("[SKIP no canvas table]", db)
            con.close()
            continue
        for t in tcanv:
            cols = [r[1] for r in cur.execute("PRAGMA table_info(%s)" % t)]
            print("\n==", db, "::", t, cols)
            rows = cur.execute("SELECT * FROM %s" % t).fetchall()
            print("rowcount:", len(rows))
            for row in rows:
                rec = dict(zip(cols, row))
                fj = rec.get("flow_json") or ""
                rec["flow_json_len"] = len(fj)
                rec["flow_json_head"] = fj[:120]
                rec.pop("flow_json", None)
                print(json.dumps(rec, ensure_ascii=False, default=str)[:600])
        con.close()
    except Exception as e:
        print("[ERR]", db, e)
