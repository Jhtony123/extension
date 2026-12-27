"""Clear 9:image to empty, let user connect their own assets."""
import sqlite3, json, sys
from pathlib import Path

DB = Path(r"D:\DesktopAgent\data\extensions\fashion_studio\plugin.db")
conn = sqlite3.connect(str(DB))
cur = conn.cursor()

cur.execute("SELECT flow_json, version FROM ext_fs_canvases WHERE id=5")
row = cur.fetchone()
flow = json.loads(row[0])
old_version = row[1]
print(f"[OK] Loaded canvas 5, version={old_version}")

nodes = flow.get("nodes", [])
node = None
for n in nodes:
    if n.get("id") == "comfyui-mtp5tku7-dz7iv":
        node = n
        break

data = node.get("data", {})
fv = data.get("fieldValues", {})
nil = data.get("nodeInfoList", [])

print(f"Before: 9:image='{fv.get('9:image','')}'")

# Clear 9:image
fv["9:image"] = ""
data["fieldValues"] = fv

# Also clear nodeInfoList fieldValue for node 9
for item in nil:
    nid = str(item.get("nodeId") or "")
    fname = str(item.get("fieldName") or "")
    if nid == "9" and fname == "image":
        item["fieldValue"] = ""

data["nodeInfoList"] = nil
data["status"] = "idle"
data["runStatus"] = "idle"
data["errorMessage"] = ""
data["lastErrorCode"] = ""
node["data"] = data

new_version = old_version + 1
flow_str = json.dumps(flow, ensure_ascii=False)
cur.execute(
    "UPDATE ext_fs_canvases SET flow_json=?, version=?, updated_at=CURRENT_TIMESTAMP WHERE id=5 AND version=?",
    (flow_str, new_version, old_version),
)
if cur.rowcount == 0:
    print("ERROR: CAS conflict")
    sys.exit(1)

conn.commit()
print(f"[OK] Cleared 9:image, version {old_version}->{new_version}")
print(f"  Now: 9:image='' 48:image='' 49:image='' — all empty, ready for you to connect")
conn.close()
