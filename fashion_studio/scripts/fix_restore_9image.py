"""Fix: restore 9:image=42, clear 48/49, update nodeInfoList fieldValue too."""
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

# 1. Restore 9:image = "42" (asset 42 exists, connected via mediaInput)
# 2. Keep 48:image = "" (no asset for this slot)
# 3. Keep 49:image = "" (the file doesn't exist)
print(f"Before: 9:image='{fv.get('9:image','')}' 48:image='{fv.get('48:image','')}' 49:image='{fv.get('49:image','')}'")

fv["9:image"] = "42"
fv["48:image"] = ""
fv["49:image"] = ""
data["fieldValues"] = fv

# Also update nodeInfoList fieldValue to match (clear stale filenames)
for item in nil:
    nid = str(item.get("nodeId") or "")
    fname = str(item.get("fieldName") or "")
    if nid == "9" and fname == "image":
        item["fieldValue"] = "42"
    elif nid in ("48", "49") and fname == "image":
        item["fieldValue"] = ""

data["nodeInfoList"] = nil
data["status"] = "idle"
data["runStatus"] = "idle"
data["errorMessage"] = ""
data["lastErrorCode"] = ""
node["data"] = data

# CAS update
new_version = old_version + 1
flow_str = json.dumps(flow, ensure_ascii=False)
cur.execute(
    "UPDATE ext_fs_canvases SET flow_json=?, version=?, updated_at=CURRENT_TIMESTAMP WHERE id=5 AND version=?",
    (flow_str, new_version, old_version),
)
affected = cur.rowcount
if affected == 0:
    print("ERROR: CAS conflict")
    sys.exit(1)

conn.commit()
print(f"[OK] Restored 9:image=42, cleared 48/49, version {old_version}->{new_version}")
print(f"  9:image='{fv['9:image']}' 48:image='{fv['48:image']}' 49:image='{fv['49:image']}'")
conn.close()
