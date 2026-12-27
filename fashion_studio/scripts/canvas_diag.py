"""Diagnose canvas 001 (id=5) why it fails to render."""
import sqlite3
import json

DB = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

# 1. Check assets 46, 52, 45 still exist
print("=== ASSET CHECK ===")
for aid in [46, 52, 45]:
    row = conn.execute(
        "SELECT id, file_path, thumbnail_path, deleted_at FROM ext_fs_assets WHERE id=?",
        (aid,),
    ).fetchone()
    if row:
        print(f"  asset {aid}: exists, deleted_at={row['deleted_at']}, file={row['file_path']}")
    else:
        print(f"  asset {aid}: NOT FOUND")

# 2. Check batchLook node data
print()
print("=== BATCHLOOK NODE DATA ===")
row = conn.execute("SELECT flow_json FROM ext_fs_canvases WHERE id=5").fetchone()
flow = json.loads(row["flow_json"])
for n in flow.get("nodes", []):
    if n.get("type") == "batchLook":
        d = n.get("data", {})
        print("  refAssetIds:", d.get("refAssetIds"))
        print("  refRoles:", d.get("refRoles"))
        print("  refKinds:", d.get("refKinds"))
        print("  looks:", d.get("looks"))
        print("  lookResults:", json.dumps(d.get("lookResults"), ensure_ascii=False))
        print("  selected:", d.get("selected"))
        print("  handleLayout:", d.get("handleLayout"))
        print("  batchLookUiFit:", d.get("batchLookUiFit"))

# 3. Check edges - are source/target nodes present?
print()
print("=== EDGE VALIDATION ===")
node_ids = {n.get("id") for n in flow.get("nodes", [])}
for e in flow.get("edges", []):
    src = e.get("source")
    tgt = e.get("target")
    print(f"  edge {src} -> {tgt}: src_ok={src in node_ids}, tgt_ok={tgt in node_ids}")

# 4. Check viewport
print()
print("=== VIEWPORT ===")
print(json.dumps(flow.get("viewport", {}), ensure_ascii=False))

# 5. Check for any node with missing/invalid data
print()
print("=== NODE DETAIL ===")
for n in flow.get("nodes", []):
    nid = n.get("id", "?")
    ntype = n.get("type", "?")
    pos = n.get("position", {})
    data = n.get("data", {})
    print(f"  {nid} ({ntype}): pos=({pos.get('x','?')},{pos.get('y','?')}), data_keys={list(data.keys())}")

# 6. Full flow_json dump to file for inspection
print()
print("=== FULL FLOW JSON ===")
print(json.dumps(flow, ensure_ascii=False, indent=2))

conn.close()
