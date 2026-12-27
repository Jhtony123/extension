"""Debug: dump ComfyUI node fieldValues + mediaInput edges to find asset_missing root cause."""
import sqlite3, json
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row

# ComfyUI node
row = conn.execute("""
    SELECT id, type, data, status, error_message
    FROM canvas_nodes
    WHERE canvas_id=5 AND type='comfyui'
""").fetchone()

if not row:
    print("[WARN] No comfyui node on canvas 5")
    conn.close()
    raise SystemExit(0)

print("=== ComfyUI Node ===")
print("id=" + str(row["id"]))
print("status=" + str(row["status"]))
print("error=" + str(row["error_message"]))

data = json.loads(row["data"]) if row["data"] else {}

# fieldValues
fv = data.get("fieldValues", {})
print("\n=== fieldValues (%d keys) ===" % len(fv))
image_fields = []
for k in sorted(fv.keys()):
    v = fv[k]
    is_img = ":image" in k
    tag = "  [IMAGE]" if is_img else ""
    print("  %s = %r%s" % (k, str(v)[:80], tag))
    if is_img:
        image_fields.append((k, v))

# nodeInfoList
nil = data.get("nodeInfoList", [])
print("\n=== nodeInfoList (%d entries) ===" % len(nil))
for ni in nil:
    nid = ni.get("nodeId", "")
    title = ni.get("title", "")
    inputs = ni.get("inputs", [])
    image_inputs = [i for i in inputs if i.get("fieldType") == "image"]
    print("  node %s (%s): %d inputs, %d image" % (nid, title, len(inputs), len(image_inputs)))
    for ii in image_inputs:
        fname = ii.get("fieldName", "")
        fval = ii.get("fieldValue", "")
        print("    IMAGE field: %s = %r" % (fname, str(fval)[:60]))

# other data keys
print("\n=== other data keys ===")
for k in sorted(data.keys()):
    if k not in ("fieldValues", "nodeInfoList"):
        print("  %s: %r" % (k, str(data[k])[:120]))

# mediaInput nodes + edges
print("\n=== mediaInput nodes ===")
mnodes = conn.execute("""
    SELECT id, type, data FROM canvas_nodes
    WHERE canvas_id=5 AND type='mediaInput'
""").fetchall()
asset_map = {}
for mn in mnodes:
    md = json.loads(mn["data"]) if mn["data"] else {}
    aid = md.get("assetId")
    label = md.get("label", "")
    print("  %s: assetId=%s label=%s" % (mn["id"], aid, label))
    if aid:
        asset_map[mn["id"]] = int(aid)

# edges
print("\n=== edges (media -> comfyui) ===")
try:
    # canvas_edges may be separate table or in canvas meta
    erows = conn.execute("""
        SELECT source, target, kind FROM canvas_edges WHERE canvas_id=5
    """).fetchall()
    for er in erows:
        print("  %s -> %s (kind=%s)" % (er["source"], er["target"], er["kind"]))
        if er["kind"] == "media" and er["target"] == row["id"]:
            src_aid = asset_map.get(er["source"])
            print("    => upstream asset_id=%s" % src_aid)
except Exception as e:
    print("  (edges query failed: %s)" % e)

# Summary
print("\n=== DIAGNOSIS ===")
print("image fields in fieldValues:")
for k, v in image_fields:
    if not v:
        print("  %s: EMPTY (should be auto-filled from upstream mediaInput)" % k)
    elif str(v).isdigit():
        print("  %s: numeric asset_id=%s (OK)" % (k, v))
    else:
        print("  %s: NON-NUMERIC value=%r (BUG: should be asset_id)" % (k, str(v)[:40]))

conn.close()
print("\n[OK] done")
