"""Fix: swap precision/device values in node 39 of the ComfyUI workflow template.

ComfyUI error:
  Node 39 (MinimaxH3LatentUpscaler3D):
    - precision: True (should be 'fp32'/'fp16'/'bf16')
    - device: 'fp16' (should be 'cuda'/'rocm'/'cpu')

The values are swapped — precision should be 'fp16', device should be 'cuda' (or similar).
"""
import json, sys
from pathlib import Path

# The marketAppId is the workflow template file
APP_ID = "bd46706e-d259-456e-abd5-fe7768fa75ab"
WF_PATH = Path(rf"D:\DesktopAgent\data\extensions\fashion_studio\comfy_workflows\{APP_ID}.json")

if not WF_PATH.is_file():
    print(f"ERROR: workflow file not found: {WF_PATH}")
    sys.exit(1)

raw = WF_PATH.read_text(encoding="utf-8")
wf = json.loads(raw)

# Find node 39
node39 = wf.get("39") or wf.get(39)
if not node39:
    # Try string key
    for k in wf:
        if str(k) == "39":
            node39 = wf[k]
            break

if not node39:
    print("ERROR: node 39 not found in workflow")
    print("Available node ids:", list(wf.keys())[:20])
    sys.exit(1)

inputs = node39.get("inputs", {})
print("=== BEFORE ===")
print(f"  precision = {repr(inputs.get('precision'))}")
print(f"  device = {repr(inputs.get('device'))}")

# The values are swapped:
#   precision has True (bool) — should be a string like 'fp16'
#   device has 'fp16' — should be 'cuda'
# Swap them back:
old_precision = inputs.get("precision")
old_device = inputs.get("device")

# Fix: precision should be 'fp16', device should be 'cuda'
inputs["precision"] = "fp16"
inputs["device"] = "cuda"

print("\n=== AFTER ===")
print(f"  precision = {repr(inputs['precision'])}")
print(f"  device = {repr(inputs['device'])}")

# Save back
node39["inputs"] = inputs
raw_new = json.dumps(wf, ensure_ascii=False, indent=2) + "\n"
WF_PATH.write_text(raw_new, encoding="utf-8")
print(f"\n[OK] Fixed node 39 in {WF_PATH.name}")
