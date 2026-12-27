"""Dump canvas 001 batchLook node data to find render crash cause."""
import sqlite3
import json

DB = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

row = conn.execute("SELECT flow_json FROM ext_fs_canvases WHERE id = 5").fetchone()
raw = row["flow_json"]
data = json.loads(raw)

print("=== ALL NODES ===")
for i, n in enumerate(data.get("nodes", [])):
    node_type = n.get("type", "?")
    node_id = n.get("id", "?")
    ndata = n.get("data", {})
    print(f"\n[{i}] type={node_type} id={node_id}")
    # Print data keys and values (truncate long values)
    for k, v in ndata.items():
        sv = str(v)
        if len(sv) > 200:
            sv = sv[:200] + "..."
        print(f"  {k}: {sv}")

print("\n=== EDGES ===")
for e in data.get("edges", []):
    print(f"  {e.get('source','?')} -> {e.get('target','?')} kind={e.get('data',{}).get('kind','?')}")

# Specifically check batchLook node for problematic fields
for n in data.get("nodes", []):
    if n.get("type") in ("batchLook", "batchMultiLook"):
        print(f"\n=== BATCH LOOK NODE DETAIL: {n['id']} ===")
        ndata = n.get("data", {})
        print(f"  refAssetIds: {ndata.get('refAssetIds', 'MISSING')}")
        print(f"  refRoles: {ndata.get('refRoles', 'MISSING')}")
        print(f"  refKinds: {ndata.get('refKinds', 'MISSING')}")
        print(f"  lookRefAssetIds: {ndata.get('lookRefAssetIds', 'MISSING')}")
        print(f"  lookRefRoles: {ndata.get('lookRefRoles', 'MISSING')}")
        print(f"  lookRefKinds: {ndata.get('lookRefKinds', 'MISSING')}")
        print(f"  looks: {ndata.get('looks', 'MISSING')}")
        print(f"  selected: {ndata.get('selected', 'MISSING')}")
        print(f"  label: {ndata.get('label', 'MISSING')}")

conn.close()
