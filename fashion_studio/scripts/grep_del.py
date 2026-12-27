import io, json, re

FP = r"D:\DesktopAgent\data\logs\system\sidecar.log"
lines = io.open(FP, "r", encoding="utf-8", errors="replace").readlines()
print("total lines:", len(lines))

# context around the delete event
idxs = [i for i, l in enumerate(lines) if "delete_canvas" in l]
print("delete_canvas line idxs:", idxs)
for i in idxs:
    lo, hi = max(0, i - 25), min(len(lines), i + 6)
    print("\n" + "=" * 30, "context L%d-L%d" % (lo + 1, hi))
    for j in range(lo, hi):
        l = lines[j].rstrip()
        # compact: keep session/tool/request fields
        try:
            d = json.loads(l)
            keep = {k: d.get(k) for k in ("event", "category", "tool", "name", "session_id", "agent_id", "request_id", "timestamp", "level", "component") if d.get(k)}
            if d.get("category") == "tool" and d.get("input"):
                keep["input"] = str(d["input"])[:300]
            print("L%d: %s" % (j + 1, json.dumps(keep, ensure_ascii=False)[:400]))
        except Exception:
            print("L%d: %s" % (j + 1, l[:300]))
