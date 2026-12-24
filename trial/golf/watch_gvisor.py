"""Every 3 s, note gVisor's processes: the most open files and memory maps any one has had, and its limit."""
import json, os, time
from pathlib import Path

most = {}
while True:
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            if "runsc" not in os.readlink(proc / "exe"):
                continue
            words = (proc / "cmdline").read_bytes().split(b"\0")
            kind = next((k for k in ("gofer", "boot") if k.encode() in words), "other")
            limit = next(l for l in (proc / "limits").read_text().splitlines() if "open files" in l).split()[3:5]
            files, maps = len(os.listdir(proc / "fd")), (proc / "maps").read_bytes().count(b"\n")
        except (OSError, StopIteration):
            continue
        old = most.get(kind, {"files": 0, "maps": 0})
        most[kind] = {"files": max(files, old["files"]), "maps": max(maps, old["maps"]), "limit": limit}
    Path("/tmp/gvisor.json").write_text(json.dumps(most))
    time.sleep(3)
