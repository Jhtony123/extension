import io, json, re, glob, os

FP = r"D:\DesktopAgent\data\logs\system\sidecar.log"
lines = io.open(FP, "r", encoding="utf-8", errors="replace").readlines()

print("=== A. all extension_mutate events (fashion_studio canvas/asset) ===")
for i, l in enumerate(lines, 1):
    if "extension_mutate" in l and "fashion_studio" in l:
        try:
            d = json.loads(l)
        except Exception:
            continue
        ev = d.get("event", "")
        if "canvas" in ev:
            print(f"L{i} ts={d.get('timestamp')} sess={d.get('session_id')} req={d.get('request_id')} :: {ev[:120]}")

print("\n=== B. request 76f0414be339 all lines ===")
for i, l in enumerate(lines, 1):
    if "76f0414be339" in l:
        print(f"L{i}: {l.rstrip()[:400]}")

print("\n=== C. any tool_call with session for delete_canvas ===")
for i, l in enumerate(lines, 1):
    if "delete_canvas" in l and "tool_call" in l:
        print(f"L{i}: {l.rstrip()[:400]}")

print("\n=== D. events near 21:49-21:51 with session_id (who was active) ===")
for i, l in enumerate(lines, 1):
    if re.search(r'"timestamp": "2026-09-07 21:(49|50|51)', l):
        try:
            d = json.loads(l)
        except Exception:
            continue
        s = d.get("session_id")
        e = d.get("event", "")
        if s or "mutate" in e or "tool_call" in e or "ui" in e.lower():
            print(f"L{i} ts={d.get('timestamp')} sess={s} name={d.get('name')} comp={d.get('component')} ev={e[:100]}")
