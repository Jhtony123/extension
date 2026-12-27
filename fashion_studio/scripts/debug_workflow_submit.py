"""Debug: extract the compiled workflow that would be sent to ComfyUI and check for issues."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()
cur.execute("SELECT flow_json FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
flow = json.loads(row[0])

# Find comfyui node
nodes = flow.get("nodes", [])
node = None
for n in nodes:
    if n.get("id") == "comfyui-mtp5tku7-dz7iv":
        node = n
        break

if not node:
    print("node not found")
    sys.exit(1)

data = node.get("data", {})
fv = data.get("fieldValues", {})
market_app_id = data.get("marketAppId", "")
print(f"marketAppId: {market_app_id}")
print(f"appName: {data.get('appName', '')}")

# Print all fieldValues
print("\n=== fieldValues ===")
for k in sorted(fv.keys()):
    v = fv[k]
    if isinstance(v, str) and len(v) > 120:
        print(f"  {k} = {v[:100]}...")
    else:
        print(f"  {k} = {v}")

# Print nodeInfoList to understand the workflow structure
print("\n=== nodeInfoList (node 49 = LoadImage?) ===")
nil = data.get("nodeInfoList", [])
for item in nil:
    nid = item.get("nodeId", "")
    if str(nid) == "49":
        print(json.dumps(item, ensure_ascii=False, indent=2))
    elif str(nid) == "48":
        print(json.dumps(item, ensure_ascii=False, indent=2))

# Check all image-type fields
print("\n=== image-type fields ===")
for item in nil:
    ft = str(item.get("fieldType") or item.get("fieldDataType") or "").lower()
    desc = str(item.get("description") or "").lower()
    if "image" in ft or "image" in desc or "loadimage" in desc:
        nid = item.get("nodeId")
        fname = item.get("fieldName")
        key = f"{nid}:{fname}"
        val = fv.get(key, "")
        print(f"  {key} = '{val}' (fieldType={ft}, desc={desc[:60]})")

conn.close()
