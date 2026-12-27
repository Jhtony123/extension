"""Debug: check current node state, all 3 image fields, and understand 400 error."""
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

# Check all 3 image fields
print("=== ALL 3 IMAGE FIELDS ===")
for k in ["9:image", "48:image", "49:image"]:
    print(f"  fieldValues['{k}'] = '{fv.get(k, '<MISSING>')}'")

# Check nodeInfoList
print("\n=== nodeInfoList image entries ===")
nil = data.get("nodeInfoList", [])
for item in nil:
    ft = str(item.get("fieldType") or "").lower()
    desc = str(item.get("description") or "").lower()
    if "image" in ft or "loadimage" in desc:
        nid = item.get("nodeId")
        fname = item.get("fieldName")
        fval = item.get("fieldValue")
        key = f"{nid}:{fname}"
        print(f"  nodeId={nid} field={fname} fieldType={ft} fieldValue='{fval}' => fieldValues key={key} => '{fv.get(key, '<MISSING>')}'")

# Check mediaInput nodes and their connections
print("\n=== mediaInput nodes (upstream references) ===")
for n in nodes:
    if n.get("type") == "mediaInput":
        nd = n.get("data", {})
        print(f"  {n.get('id')}: assetId={nd.get('assetId')}, label={nd.get('label')}")

# Check edges to comfyui node
print("\n=== edges to comfyui node ===")
edges = flow.get("edges", [])
for e in edges:
    if e.get("target") == "comfyui-mtp5tku7-dz7iv" or e.get("targetNode") == "comfyui-mtp5tku7-dz7iv" or e.get("to") == "comfyui-mtp5tku7-dz7iv":
        print(f"  {json.dumps(e, ensure_ascii=False)}")

# Now check: what does the workflow look like after compile?
# The key question: node 9 LoadImage should have image="42" (asset_id)
# but we see it's empty now. Did my fix accidentally clear it?
print("\n=== FULL fieldValues (current) ===")
for k in sorted(fv.keys()):
    v = fv[k]
    if isinstance(v, str) and len(v) > 100:
        print(f"  {k} = {v[:80]}...")
    else:
        print(f"  {k} = {v}")

conn.close()
