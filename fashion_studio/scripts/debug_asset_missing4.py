"""Debug: dump ComfyUI node from flow_json in ext_fs_canvases to find asset_missing root cause."""
import sqlite3, json
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row

# Canvas 5 flow_json
row = conn.execute("""
    SELECT id, name, flow_json, version
    FROM ext_fs_canvases
    WHERE id=5
""").fetchone()

if not row:
    print("[WARN] Canvas 5 not found")
    conn.close()
    raise SystemExit(0)

print("=== Canvas %s (v%s) ===" % (row["name"], row["version"]))
flow = json.loads(row["flow_json"]) if row["flow_json"] else {}
nodes = flow.get("nodes", [])
edges = flow.get("edges", [])
print("nodes=%d edges=%d" % (len(nodes), len(edges)))

# Find comfyui node
comfy_node = None
media_nodes = []
for n in nodes:
    ntype = n.get("type", "")
    nid = n.get("id", "")
    data = n.get("data", {})
    if ntype == "comfyui":
        comfy_node = n
    elif ntype == "mediaInput":
        media_nodes.append(n)

if not comfy_node:
    print("[WARN] No comfyui node found!")
else:
    nd = comfy_node.get("data", {})
    print("\n=== ComfyUI Node %s ===" % comfy_node.get("id", ""))
    print("status=%s" % nd.get("status", ""))

    # fieldValues
    fv = nd.get("fieldValues", {})
    print("\n--- fieldValues (%d keys) ---" % len(fv))
    image_fields = []
    for k in sorted(fv.keys()):
        v = fv[k]
        is_img = ":image" in k
        tag = "  [IMAGE]" if is_img else ""
        print("  %s = %r%s" % (k, str(v)[:80], tag))
        if is_img:
            image_fields.append((k, v))

    # nodeInfoList
    nil = nd.get("nodeInfoList", [])
    print("\n--- nodeInfoList (%d entries) ---" % len(nil))
    nil_image_fields = []
    for ni in nil:
        nid2 = ni.get("nodeId", "")
        title = ni.get("title", "")
        inputs = ni.get("inputs", [])
        img_inputs = [i for i in inputs if i.get("fieldType") == "image"]
        print("  node %s (%s): %d inputs, %d image" % (nid2, title, len(inputs), len(img_inputs)))
        for ii in img_inputs:
            fname = ii.get("fieldName", "")
            fval = ii.get("fieldValue", "")
            print("    IMAGE: %s = %r" % (fname, str(fval)[:60]))
            nil_image_fields.append((nid2, fname, fval))

    # other data keys
    print("\n--- other data keys ---")
    for k in sorted(nd.keys()):
        if k not in ("fieldValues", "nodeInfoList"):
            print("  %s: %r" % (k, str(nd[k])[:120]))

# mediaInput nodes
print("\n=== mediaInput nodes (%d) ===" % len(media_nodes))
asset_map = {}
for mn in media_nodes:
    md = mn.get("data", {})
    aid = md.get("assetId")
    label = md.get("label", "")
    print("  %s: assetId=%s label=%s" % (mn.get("id", ""), aid, label))
    if aid:
        asset_map[mn.get("id", "")] = int(aid)

# edges targeting comfyui
if comfy_node:
    comfy_id = comfy_node.get("id", "")
    print("\n=== edges -> %s ===" % comfy_id)
    for e in edges:
        if e.get("target") == comfy_id:
            src = e.get("source", "")
            kind = e.get("kind", e.get("label", ""))
            src_aid = asset_map.get(src)
            print("  %s -> %s (kind=%s) upstream_asset=%s" % (src, comfy_id, kind, src_aid))

# Diagnosis
print("\n=== DIAGNOSIS ===")
if comfy_node:
    nd = comfy_node.get("data", {})
    fv = nd.get("fieldValues", {})
    print("fieldValues image fields:")
    for k, v in image_fields:
        if not str(v).strip():
            print("  %s: EMPTY (will be skipped by compiler, keeps original workflow value)" % k)
        elif str(v).isdigit():
            print("  %s: numeric asset_id=%s (OK)" % (k, v))
        else:
            print("  %s: NON-NUMERIC=%r (BUG! compiler will try resolve_asset and fail)" % (k, str(v)[:40]))

    print("\nnodeInfoList image fields:")
    for nid2, fname, fval in nil_image_fields:
        if not str(fval).strip():
            print("  %s:%s: EMPTY" % (nid2, fname))
        elif str(fval).isdigit():
            print("  %s:%s: numeric=%s (OK)" % (nid2, fname, fval))
        else:
            print("  %s:%s: NON-NUMERIC=%r (BUG!)" % (nid2, fname, str(fval)[:40]))

conn.close()
print("\n[OK] done")
