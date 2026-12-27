import io, json, re

FP = r"D:\DesktopAgent\data\logs\system\workflow.log"
PAT = re.compile(r'"canvas_id":\s*5[,}]|delete_canvas|画布-001')
best = None
hits = []
with io.open(FP, "r", encoding="utf-8", errors="replace") as f:
    for i, line in enumerate(f, 1):
        if PAT.search(line):
            hits.append((i, line.rstrip()))

print("total hits:", len(hits))
print("\n--- LAST 6 HITS (truncated) ---")
for i, l in hits[-6:]:
    print(f"L{i}: {l[:400]}")

# find newest version number for canvas 5 across the whole log
vmax = 0; vmaxline = None
for i, l in hits:
    for m in re.finditer(r'"canvas_id":\s*5,\s*"name":\s*"未命名画布-001",\s*"group_id":[^,]*,\s*"version":\s*(\d+)', l):
        v = int(m.group(1))
        if v > vmax:
            vmax, vmaxline = v, i
print("\nmax canvas5 version seen in workflow.log:", vmax, "at line", vmaxline)

# check delete_canvas occurrences in workflow.log
print("\n--- delete_canvas mentions ---")
n = 0
for i, l in hits:
    if "delete_canvas" in l:
        n += 1
        if n <= 5:
            print(f"L{i}: {l[:500]}")
print("delete_canvas hit count:", n)
