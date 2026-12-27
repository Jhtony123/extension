import sqlite3, json

BAK = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db.bak_dirty"
con = sqlite3.connect("file:" + BAK.replace("\\", "/") + "?mode=ro", uri=True)
cur = con.cursor()
row = cur.execute("SELECT flow_json, thumbnail_path, metadata, version FROM ext_fs_canvases WHERE id=5").fetchone()
fj, thumb, meta, ver = row
print("canvas5 ver:", ver, "flow_len:", len(fj), "thumb_len:", len(thumb or ""), "meta:", (meta or "")[:200])
j = json.loads(fj)
print("viewport:", j.get("viewport"))
print("row total bytes (flow+thumb):", len(fj) + len(thumb or ""))
for n in j["nodes"]:
    d = n.get("data") or {}
    print("node", n["id"], n["type"], "data keys:", list(d.keys())[:12], "pos:", n.get("position"))
# compare: canvas 6 in live DB
con2 = sqlite3.connect(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
r6 = con2.execute("SELECT LENGTH(flow_json), LENGTH(thumbnail_path) FROM ext_fs_canvases WHERE id=6").fetchone()
print("live canvas6 flow_len, thumb_len:", r6)
con.close(); con2.close()
