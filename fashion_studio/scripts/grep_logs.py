import re, io

FILES = [
    r"D:\DesktopAgent\data\logs\system\sidecar.log",
    r"D:\DesktopAgent\data\logs\system\workflow.log",
]
PAT = re.compile(r"delete_canvas|canvas_delete|canvases.*(DELETE|deleted)|DELETE.*ext_fs_canvases|画布-001|canvas.*id=5|canvas/5|canvases/5", re.I)

for fp in FILES:
    print("=" * 20, fp)
    hits = 0
    try:
        with io.open(fp, "r", encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                if PAT.search(line):
                    hits += 1
                    if hits <= 60:
                        print(f"L{i}: {line.rstrip()[:300]}")
    except Exception as e:
        print("ERR", e)
    print("total hits:", hits)
