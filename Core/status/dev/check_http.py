"""Exercise the actual Docker HTTP service using the synthetic fixture."""
import csv
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

URL = "http://127.0.0.1:8000"


def read(path):
    with urllib.request.urlopen(URL + path, timeout=3) as response:
        return response.read().decode()


if __name__ == "__main__":
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            state = json.loads(read("/status/json"))
            if state["pipeline"].get("days") and state["versions"].get("revision") and state["checked"]:
                break
        except (OSError, ValueError):
            pass
        time.sleep(1)
    else:
        raise SystemExit("Status service did not collect all fixture snapshots")
    pipeline = state["pipeline"]
    assert not pipeline["error"], pipeline["error"]
    assert sum(d["created"] for d in pipeline["days"]) == 2
    assert sum(d["merged"] for d in pipeline["days"]) == 1
    assert pipeline["backlog"]["waiting"] == 1
    assert pipeline["first_patch"]["pass"] == 1
    assert state["versions"]["lean"] == "leanprover/lean4:v4.36.0"
    assert "mathlib" not in state["versions"] and "physlib" not in state["versions"]
    assert read("/status/health").strip() == "ok"
    page = read("/status")
    for label in ("Pipeline activity", "Daily activity", "Configured Lean toolchain",
                  "Review outcomes", "Reviewer servers"):
        assert label in page, label
    raw_csv = read("/status/pipeline.csv")
    rows = list(csv.DictReader(io.StringIO(raw_csv)))
    assert len(rows) == 30
    assert sum(int(row["merged"]) for row in rows) == 1
    try:
        read("/status/not-a-route")
    except urllib.error.HTTPError as error:
        assert error.code == 404
    else:
        raise AssertionError("Unknown status route did not return 404")
    directory = Path("validation")
    directory.mkdir(exist_ok=True)
    (directory / "fixture-status.html").write_text(page, encoding="utf-8")
    (directory / "fixture-status.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    (directory / "fixture-pipeline.csv").write_text(raw_csv, encoding="utf-8")
    print("Docker HTTP smoke tests passed (synthetic Gerrit fixture).")
