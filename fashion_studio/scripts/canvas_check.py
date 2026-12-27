"""Check canvas 001 flow_json validity and diagnose why it won't render."""
import sqlite3
import json
import os

DB = r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db"
conn = sqlite3.connect(DB)
conn.row_factory = sqlite3.Row

row = conn.execute(
    "SELECT id, name, flow_json FROM ext_fs_canvases WHERE id = 5"
).fetchone()
if not row:
    print("CANVAS 5 NOT FOUND")
    conn.close()
    exit()

raw = row["flow_json"]
canvas_id = row["id"]
canvas_name = row["name"]
print(f"canvas id={canvas_id} name={canvas_name}")
print(f"flow_json raw length: {len(raw)}")
print(f"first 300 chars:\n{raw[:300]}")
print(f"\nlast 300 chars:\n{raw[-300:]}")
print()

# Try to parse JSON
try:
    data = json.loads(raw)
    print("JSON parse: OK")
    top_keys = list(data.keys()) if isinstance(data, dict) else type(data).__name__
    print(f"top keys: {top_keys}")

    if isinstance(data, dict):
        nodes = data.get("nodes", [])
        edges = data.get("edges", [])
        print(f"nodes count: {len(nodes) if isinstance(nodes, list) else 'N/A'}")
        print(f"edges count: {len(edges) if isinstance(edges, list) else 'N/A'}")

        if isinstance(nodes, list) and nodes:
            first = nodes[0]
            print(f"first node keys: {list(first.keys()) if isinstance(first, dict) else type(first).__name__}")
            print(f"first node type: {first.get('type', 'N/A') if isinstance(first, dict) else 'N/A'}")

            # Check for invalid nodes (no id, no type, null data)
            invalid_nodes = []
            for i, n in enumerate(nodes):
                if not isinstance(n, dict):
                    invalid_nodes.append((i, "not_dict"))
                    continue
                if not n.get("id"):
                    invalid_nodes.append((i, "no_id"))
                if not n.get("type"):
                    invalid_nodes.append((i, "no_type"))
                if n.get("data") is None:
                    invalid_nodes.append((i, "null_data"))
            if invalid_nodes:
                print(f"invalid nodes: {len(invalid_nodes)} -> {invalid_nodes[:20]}")
            else:
                print("invalid nodes: 0 (all OK)")

            # List all node types
            type_counts = {}
            for n in nodes:
                if isinstance(n, dict):
                    t = n.get("type", "unknown")
                    type_counts[t] = type_counts.get(t, 0) + 1
            print(f"node types: {json.dumps(type_counts, ensure_ascii=False)}")

        # Check edges for issues
        if isinstance(edges, list) and edges:
            invalid_edges = []
            for i, e in enumerate(edges):
                if not isinstance(e, dict):
                    invalid_edges.append((i, "not_dict"))
                    continue
                if not e.get("id"):
                    invalid_edges.append((i, "no_id"))
                if not e.get("source") or not e.get("target"):
                    invalid_edges.append((i, "no_source_or_target"))
            if invalid_edges:
                print(f"invalid edges: {len(invalid_edges)} -> {invalid_edges[:20]}")
            else:
                print("invalid edges: 0 (all OK)")

        # Check viewport
        vp = data.get("viewport")
        print(f"viewport: {json.dumps(vp, ensure_ascii=False) if vp else 'None'}")

except json.JSONDecodeError as e:
    print(f"JSON parse FAILED: {e}")
    print(f"error at pos {e.pos}, line {e.lineno}, col {e.colno}")
    start = max(0, e.pos - 200)
    end = min(len(raw), e.pos + 200)
    print(f"context:\n...{raw[start:end]}...")

conn.close()
