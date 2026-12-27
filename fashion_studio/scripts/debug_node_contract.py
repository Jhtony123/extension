"""Debug: get node contract schema to find writable field path for 49:image."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()
cur.execute("SELECT flow_json FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
flow = json.loads(row[0])
raw_nodes = flow.get("nodes", [])

node = None
for n in raw_nodes:
    if n.get("id") == "comfyui-mtp5tku7-dz7iv":
        node = n
        break

if not node:
    print("node not found")
    sys.exit(1)

# Print all top-level keys of node
print("=== NODE TOP-LEVEL KEYS ===")
for k in node:
    v = node[k]
    t = type(v).__name__
    if isinstance(v, str) and len(v) > 200:
        print(f"  {k}: ({t}) {v[:100]}...")
    elif isinstance(v, (dict, list)):
        print(f"  {k}: ({t}) keys/items={list(v.keys()) if isinstance(v, dict) else len(v)}")
    else:
        print(f"  {k}: ({t}) {v}")

# Print schema/contract fields
print("\n=== NODE DATA KEYS ===")
data = node.get("data", {})
for k in data:
    v = data[k]
    t = type(v).__name__
    if isinstance(v, str) and len(v) > 200:
        print(f"  {k}: ({t}) {v[:100]}...")
    elif isinstance(v, (dict, list)):
        if k == "fieldValues":
            print(f"  {k}: ({t}) {len(v)} entries")
            for fk in sorted(v.keys()):
                print(f"    {fk} = {v[fk][:80] if isinstance(v[fk], str) else v[fk]}")
        elif k == "nodeInfoList":
            print(f"  {k}: ({t}) {len(v)} items")
            for item in v[:3]:
                print(f"    nodeId={item.get('nodeId')} fieldName={item.get('fieldName')} fieldType={item.get('fieldType')}")
        else:
            print(f"  {k}: ({t}) keys={list(v.keys()) if isinstance(v, dict) else len(v)}")
    else:
        print(f"  {k}: ({t}) {v}")

# Look for schema/contract/mapping info
for key in ["schema", "contract", "contractVersion", "mappings", "ports"]:
    if key in data:
        print(f"\n=== {key.upper()} ===")
        print(json.dumps(data[key], ensure_ascii=False, indent=2)[:3000])

conn.close()
