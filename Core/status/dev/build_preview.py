"""Generate a static fork preview from public Frontier data, never local health checks."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import urllib.request

BASE = "https://frontier.physlib.io"
os.environ["GERRIT_URL"] = BASE
os.environ["PUBLIC_URL"] = BASE
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import status


def build(output):
    # Only use the existing public health endpoint for infrastructure checks:
    # the runner's own disk, TLS and update state would be meaningless here.
    with urllib.request.urlopen(BASE + "/status/json", timeout=20) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Public health snapshot too large")
    health = json.loads(raw)
    checks = health["checks"]
    if not checks or not all(c["state"] in status.LABELS for c in checks.values()):
        raise ValueError("Invalid public health snapshot")
    # Select only the public health data rendered by Core.
    status.STATE.update(checked=health["checked"], checks=checks,
                        reviewers=health.get("reviewers", []), merges=health.get("merges", []))
    status.refresh_pipeline()
    status.refresh_versions()
    status.refresh_observatory()
    for key in ("pipeline", "versions", "observatory"):
        if status.STATE[key].get("error") or not status.STATE[key].get("checked"):
            raise RuntimeError(f"Preview collection failed: {key}")
    output.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    page = status.render()
    page = page.replace('<meta http-equiv="refresh" content="60">', '')
    page = page.replace('<h1>Server status</h1>', '<h1>PhyslibFrontier analytics</h1>')
    page = page.replace('<title>Server status · PhyslibFrontier</title>', '<title>PhyslibFrontier analytics · Preview</title>')
    page = page.replace('<nav class="sections"', (
        '<p class="sub"><strong>Unofficial development preview.</strong> Static snapshot generated '
        + stamp + ' UTC. Not a live uptime monitor. '
        '<a href="https://arena.physlib.io/">Open Arena</a> · '
        '<a href="https://frontier.physlib.io/status">Live Core status</a>.</p>'
        '<nav class="sections"'))
    page = page.replace("All systems normal", "All checks passed at source snapshot")
    page = page.replace("Something needs attention", "Attention required at source snapshot")
    page = page.replace("UTC, every minute.", "UTC (source health snapshot).")
    page = page.replace('href="/status/json"', 'href="status.json"')
    page = page.replace('href="/status/pipeline.csv"', 'href="pipeline.csv"')
    page = page.replace('href="/status/observatory.csv"', 'href="observatory.csv"')
    page = page.replace('href="/status/health"', 'href="https://frontier.physlib.io/status/health"')
    page = page.replace('>/status/json</a>', '>JSON snapshot</a>')
    page = page.replace('>uptime monitors:', '>uptime monitors:')
    # Preserve the public page style while distinguishing a snapshot from the live service.
    (output / "index.html").write_text(page, encoding="utf-8")
    (output / "status.json").write_text(json.dumps({**status.STATE, "preview_generated_at": stamp}, indent=2), encoding="utf-8")
    (output / "pipeline.csv").write_text(status.pipeline_csv(status.STATE["pipeline"]), encoding="utf-8")
    (output / "observatory.csv").write_text(status.observatory_csv(status.STATE["observatory"]), encoding="utf-8")
    (output / ".nojekyll").touch()
    print("Static preview generated at", stamp)


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "preview"))
