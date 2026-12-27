"""Read canvas 001 flow_json and check for batchLook/batchMultiLook nodes."""
import sqlite3
import json
import os

db = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
conn = sqlite3.connect(db)
conn.row_factory = sqlite3.Row

row = conn.execute(
    "SELECT id, name, flow_json, version FROM ext_fs_canvases WHERE id = 5"
).fetchone()

if not row:
    print("Canvas 001 not found!")
else:
    print(f"Canvas id={row['id']} name={row['name']} version={row['version']}")
    flow = json.loads(row["flow_json"])
    nodes = flow.get("nodes", [])
    edges = flow.get("edges", [])
    print(f"Nodes: {len(nodes)} Edges: {len(edges)}")
    print()

    # Check for batchLook / batchMultiLook nodes
    batch_nodes = [n for n in nodes if n.get("type") in ("batchLook", "batchMultiLook")]
    print(f"batchLook/batchMultiLook nodes: {len(batch_nodes)}")
    for n in batch_nodes:
        d = n.get("data", {})
        print(f"  id={n['id']} type={n['type']} label={d.get('label','')}")
        print(f"    refAssetIds={d.get('refAssetIds')}")
        print(f"    refRoles={d.get('refRoles')}")
        print(f"    refKinds={d.get('refKinds')}")
        print(f"    lookRefAssetIds={d.get('lookRefAssetIds')}")
        print(f"    lookRefRoles={d.get('lookRefRoles')}")
        print(f"    lookRefKinds={d.get('lookRefKinds')}")
        print(f"    looks={d.get('looks')}")
        print(f"    selected={d.get('selected')}")
        print(f"    runLimit={d.get('runLimit')}")
        print(f"    jobGapSec={d.get('jobGapSec')}")
        print(f"    all data keys: {list(d.keys())}")
        print()

    # List all node types
    type_counts = {}
    for n in nodes:
        t = n.get("type", "unknown")
        type_counts[t] = type_counts.get(t, 0) + 1
    print("Node type counts:", json.dumps(type_counts, ensure_ascii=False))

conn.close()
