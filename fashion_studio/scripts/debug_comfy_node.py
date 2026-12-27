"""Debug: extract comfyui node data from canvas 5 to find asset_missing reference."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()
cur.execute("SELECT flow_json FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
if not row:
    print("canvas 5 not found")
    sys.exit(1)

flow = json.loads(row[0])
raw_nodes = flow.get("nodes", [])

# Handle both list and dict formats
node = None
if isinstance(raw_nodes, list):
    for n in raw_nodes:
        if n.get("id") == "comfyui-mtp5tku7-dz7iv":
            node = n
            break
elif isinstance(raw_nodes, dict):
    node = raw_nodes.get("comfyui-mtp5tku7-dz7iv", {})

if not node:
    print("node comfyui-mtp5tku7-dz7iv not found")
    print("available node ids:", [n.get("id") for n in raw_nodes] if isinstance(raw_nodes, list) else list(raw_nodes.keys()))
    sys.exit(1)

print("=== NODE DATA ===")
print(json.dumps(node, ensure_ascii=False, indent=2)[:8000])

print("\n=== DATA FIELD ===")
data = node.get("data", {})
if isinstance(data, str):
    try:
        data = json.loads(data)
    except:
        pass
print(json.dumps(data, ensure_ascii=False, indent=2)[:8000])

# Search for the missing filename in entire flow
target = "局部截取"
print(f"\n=== SEARCHING FOR '{target}' IN FLOW ===")
flow_str = json.dumps(flow, ensure_ascii=False)
idx = 0
count = 0
while True:
    idx = flow_str.find(target, idx)
    if idx == -1:
        break
    count += 1
    snippet = flow_str[max(0, idx-80):idx+120]
    print(f"  [{count}] ...{snippet}...")
    idx += len(target)

print(f"\nTotal occurrences: {count}")
conn.close()
