"""Fix: clear fieldValues["49:image"] in comfyui node to resolve asset_missing."""
import sqlite3, json, sys, time
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()

# Load canvas 5 flow_json
cur.execute("SELECT flow_json, version FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
if not row:
    print("ERROR: canvas 5 not found")
    sys.exit(1)

flow = json.loads(row[0])
old_version = row[1]
print(f"[OK] Loaded canvas 5, version={old_version}")

# Find the comfyui node
nodes = flow.get("nodes", [])
node = None
for n in nodes:
    if n.get("id") == "comfyui-mtp5tku7-dz7iv":
        node = n
        break

if not node:
    print("ERROR: node comfyui-mtp5tku7-dz7iv not found")
    sys.exit(1)

# Check current value
data = node.get("data", {})
fv = data.get("fieldValues", {})
old_val = fv.get("49:image", "")
print(f"[OK] Found node. fieldValues['49:image'] = '{old_val}'")

if old_val != "局部截取_20260905_230620.png":
    print(f"WARN: expected '局部截取_20260905_230620.png' but got '{old_val}'")

# Clear the field
fv["49:image"] = ""
data["fieldValues"] = fv
# Also clear runStatus/errorMessage so node can be re-run
data["status"] = "idle"
data["runStatus"] = "idle"
data["errorMessage"] = ""
data["lastErrorCode"] = ""
node["data"] = data

# Save back with version increment (CAS)
new_version = old_version + 1
flow_str = json.dumps(flow, ensure_ascii=False)
cur.execute(
    "UPDATE ext_fs_canvases SET flow_json=?, version=?, updated_at=CURRENT_TIMESTAMP WHERE id=5 AND version=?",
    (flow_str, new_version, old_version),
)
affected = cur.rowcount
if affected == 0:
    print("ERROR: CAS conflict - version changed, abort")
    sys.exit(1)

conn.commit()
print(f"[OK] Cleared 49:image, reset node status, version {old_version}->{new_version}")
conn.close()
