"""Fix: inject upstream mediaInput asset_ids into ComfyUI image fieldValues.

Root cause: fieldValues for image fields contain filenames (e.g. '局部截取_20260905_230620.png')
instead of numeric asset_ids. The compiler's resolve_asset() calls int() which fails → asset_missing.

Fix: for each image field in fieldValues that has a non-numeric value,
replace it with the corresponding upstream mediaInput asset_id (round-robin).
"""
import sqlite3, json, re
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
CANVAS_ID = 5

conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row

row = conn.execute("""
    SELECT id, flow_json, version FROM ext_fs_canvases WHERE id=?
""", (CANVAS_ID,)).fetchone()

if not row:
    print("[ERROR] Canvas %d not found" % CANVAS_ID)
    conn.close()
    raise SystemExit(1)

flow = json.loads(row["flow_json"])
nodes = flow.get("nodes", [])
edges = flow.get("edges", [])

# Collect upstream mediaInput asset_ids targeting the comfyui node
comfy_node = None
upstream_assets = []
for n in nodes:
    if n.get("type") == "comfyui":
        comfy_node = n
    elif n.get("type") == "mediaInput":
        md = n.get("data", {})
        aid = md.get("assetId")
        if aid:
            upstream_assets.append((n.get("id"), int(aid), md.get("label", "")))

comfy_id = comfy_node.get("id", "") if comfy_node else ""
print("[INFO] ComfyUI node: %s" % comfy_id)
print("[INFO] upstream mediaInput assets: %s" % upstream_assets)

# Map: edge source -> asset_id (ordered by edge order)
edge_assets = []
for e in edges:
    if e.get("target") == comfy_id:
        src = e.get("source", "")
        for mid, aid, label in upstream_assets:
            if mid == src:
                edge_assets.append(aid)
                break

print("[INFO] ordered edge assets: %s" % edge_assets)

if not comfy_node:
    print("[ERROR] no comfyui node")
    conn.close()
    raise SystemExit(1)

nd = comfy_node.get("data", {})
fv = nd.get("fieldValues", {})

# Find all image fields with non-numeric values
image_fields = []
for k in sorted(fv.keys()):
    v = str(fv[k]).strip()
    if ":image" in k:
        if not v or v.isdigit():
            print("[SKIP] %s already numeric or empty: %r" % (k, v))
        else:
            print("[FIX] %s: %r -> needs asset_id" % (k, v))
            image_fields.append(k)

if not image_fields:
    print("[OK] No image fields need fixing. Clearing them instead.")
    # Clear all image fields so compiler skips them (keeps original workflow values)
    for k in list(fv.keys()):
        if ":image" in k:
            fv[k] = ""
            print("  cleared %s" % k)
else:
    # Assign asset_ids round-robin from edge_assets
    for i, k in enumerate(image_fields):
        if edge_assets:
            aid = edge_assets[i % len(edge_assets)]
            old = fv[k]
            fv[k] = str(aid)
            print("  %s: %r -> %d" % (k, old, aid))
        else:
            # No upstream — clear it
            fv[k] = ""
            print("  %s: %r -> (cleared, no upstream)" % (k, fv[k]))

nd["fieldValues"] = fv
comfy_node["data"] = nd

# Also clear error status
nd["status"] = ""
nd["runStatus"] = ""
nd.pop("errorMessage", None)
nd.pop("lastErrorCode", None)

# Write back
flow["nodes"] = nodes  # already modified in-place via comfy_node ref
new_flow = json.dumps(flow, ensure_ascii=False)
new_version = row["version"] + 1

conn.execute("""
    UPDATE ext_fs_canvases SET flow_json=?, version=? WHERE id=?
""", (new_flow, new_version, CANVAS_ID))
conn.commit()

print("\n[OK] Canvas %d updated to v%d" % (CANVAS_ID, new_version))
print("[OK] %d image fields fixed" % len(image_fields))
print("[OK] error status cleared")
conn.close()
