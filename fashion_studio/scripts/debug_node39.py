"""Debug: find precision/device fields in node 39 of comfyui workflow."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()
cur.execute("SELECT flow_json FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
flow = json.loads(row[0])

nodes = flow.get("nodes", [])
node = None
for n in nodes:
    if n.get("id") == "comfyui-mtp5tku7-dz7iv":
        node = n
        break

data = node.get("data", {})
fv = data.get("fieldValues", {})
nil = data.get("nodeInfoList", [])

# Find all fields related to node 39
print("=== fieldValues for node 39 ===")
for k in sorted(fv.keys()):
    if k.startswith("39:"):
        print(f"  {k} = {repr(fv[k])}")

# Find nodeInfoList entries for node 39
print("\n=== nodeInfoList for node 39 ===")
for item in nil:
    if str(item.get("nodeId") or "") == "39":
        print(json.dumps(item, ensure_ascii=False, indent=2))

# Also check the workflow JSON for node 39 directly
print("\n=== workflow node 39 inputs ===")
wf = data.get("workflow", {})
if not wf:
    # try fieldValues or direct workflow
    wf_str = json.dumps(flow, ensure_ascii=False)
    # search for "39" in workflow
    import re
    # The workflow is typically in fieldValues or embedded
    # Let's check if there's a "workflow" or "flow" key
    print("data keys:", list(data.keys()))

# Search entire flow for node "39" inputs
print("\n=== Search '39' in flow ===")
flow_str = json.dumps(flow, ensure_ascii=False)
# Find node 39 in workflow
for n in nodes:
    nid = n.get("id") or n.get("nodeId")
    if str(nid) == "39":
        print("Found node 39 in flow nodes:", json.dumps(n, ensure_ascii=False)[:500])

# Check if workflow is embedded in data
if "workflow" in data:
    wf = data["workflow"]
    if isinstance(wf, str):
        wf = json.loads(wf)
    node39 = wf.get("39") or wf.get(39)
    if node39:
        print("\n=== workflow node 39 ===")
        print(json.dumps(node39, ensure_ascii=False, indent=2)[:2000])

conn.close()
