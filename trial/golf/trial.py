"""trial.py reviewer-1|reviewer-2|reviewer-3|gvisor-*|writer: the golf task end to end, on a Core, a reviewer and a writer run from this checkout.

Everything is the repository's own code in its --local mode, on this machine only. Changed here, in this checkout:
addresses (nothing talks to the live Core or Arena), sizes that fit a small machine, and the AI, which a stand-in
replaces. `reviewer-N`: changes pushed by hand, good and bad, and what the reviewer does with each (a third of them). `writer`: the writer
makes a golf with a scripted agent, tries a bad one first, uploads it, and the reviewer merges it.
"""
import base64, hashlib, http.server, json, os, re, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path

META = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CORE = "http://localhost:8090"
ORBIT = "PhyslibFrontier/Relativity/Poincare/MomentumAction.lean"
MASS = "PhyslibFrontier/Relativity/Tensors/RealTensor/MassShell/MomentumOrbit.lean"
results = []


def sh(*args, **options):
    print("+", " ".join(map(str, args))[:200], flush=True)
    return subprocess.run(list(map(str, args)), check=True, **options)


def edit(path, *pairs):
    text = (META / path).read_text()
    for old, new in pairs:
        text, count = re.subn(old, new, text, flags=re.M)
        assert count == 1, (path, old, count)
    (META / path).write_text(text)


def rest(path, method="GET", body=None, user=None):
    headers = {"Content-Type": "application/json"}
    if user:
        headers["Authorization"] = "Basic " + base64.b64encode(":".join(user).encode()).decode()
    request = urllib.request.Request(f"{CORE}/{'a/' if user else ''}{path}", method=method, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(request, timeout=60) as answer:
        return json.loads(answer.read().decode().removeprefix(")]}'") or "null")


def account(kind, name):
    out = sh("./Core/initial-setup", "--local", kind, name, cwd=META, stdout=subprocess.PIPE, text=True).stdout
    password = re.search(r"keep it private\):\s+(\S+)", out)[1]
    print(f"::add-mask::{password}")
    return name, password


def private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(text)
    path.chmod(0o600)


def start_core():
    # On Linux a container reaches this machine at the bridge's address, where the local Core doesn't listen.
    bridge = sh("docker", "network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}",
                stdout=subprocess.PIPE, text=True).stdout.strip()
    edit("Core/compose.local.yaml", (r'^( +- )"127\.0\.0\.1:(.*:8080)"$', rf'\1"127.0.0.1:\2"\n\1"{bridge}:\2"'))
    sh("./Core/initial-setup", "--local", cwd=META)
    sh("docker", "run", "--rm", "--add-host", "host.docker.internal:host-gateway", "alpine", "wget", "-q", "-T", "20", "-O", "-",
       "http://host.docker.internal:8090/config/server/version")
    author = account("--create-account", "writer-1")
    saved = sh("docker", "run", "--rm", "-v", "physlib-core-local_setup-state:/s", "alpine", "cat", "/s/admin.json",
               stdout=subprocess.PIPE, text=True).stdout
    admin = json.loads(saved)
    rest("accounts/writer-1/emails/writer-1@example.com", "PUT", {"no_confirmation": True, "preferred": True},
         (admin["user"], admin["password"]))
    return author


def start_reviewer():
    edit("Reviewer/reviewer.toml", (r'^arena_url = .*$', 'arena_url = ""'), (r"^enabled = true$", "enabled = false"),
         (r"^poll_seconds = 60 .*$", "poll_seconds = 10"), (r"^cpus = 16 .*$", "cpus = 4"),
         (r'^memory = "64g"$', 'memory = "12g"'), (r"^script_parallel = 12 .*$", "script_parallel = 2"))
    edit("Reviewer/app/Dockerfile", (r'"main.py"', '"trial_main.py"'))
    (META / "Reviewer/app/trial_main.py").write_text((HERE / "trial_main.py").read_text())
    name, password = account("--create-reviewer-account", "reviewer-1")
    private(META / "Reviewer/server/.env.local", f"GERRIT_URL={CORE}/\nGERRIT_USER={name}\n")
    private(META / "Reviewer/server/.secrets-local/gerrit-http-password", password)
    sh("./Reviewer/server/setup", "--local", cwd=META, stdin=subprocess.DEVNULL)


def verdict(number, minutes):
    """Wait for the reviewer: (what became of the change, the reviewer's message, its steps that failed)."""
    end = time.time() + minutes * 60
    while time.time() < end:
        container = sh("docker", "ps", "-aqf", "name=physlib-reviewer-local-reviewer", stdout=subprocess.PIPE, text=True).stdout.split()[0]
        restarts = sh("docker", "inspect", "-f", "{{.RestartCount}}", container, stdout=subprocess.PIPE, text=True).stdout
        assert int(restarts) < 5, "The reviewer keeps stopping; see its log."
        change = rest(f"changes/{number}?o=DETAILED_LABELS&o=MESSAGES")
        votes = {label: sorted({v.get("value", 0) for v in info.get("all", [])} - {0}) for label, info in change["labels"].items()}
        said = [m["message"] for m in change["messages"] if "CI: " in m["message"] or "blocked" in m["message"]]
        if said and (change["status"] == "MERGED" or any(-1 in v for v in votes.values())):
            failed = re.search(r"CI: failed \(([^)\n]*)\)", said[-1])
            return change["status"], said[-1], re.findall(r"`([^`]+)`", failed[1]) if failed else []
        time.sleep(30)
    raise SystemExit(f"No verdict on change {number} in {minutes} minutes.")


def record(name, ok, detail):
    results.append(ok)
    line = f"{'as expected' if ok else 'UNEXPECTED'}: {name}: {detail}"
    print(line, flush=True)
    text = line[:3000].replace("%", "%25").replace("\n", "%0A")
    print(f"::{'notice' if ok else 'error'} title={'OK' if ok else 'UNEXPECTED'} {name}::{text}", flush=True)


def build_log(number):
    """The errors and warnings in the reviewer's whole build log (its message has only the end), and the machine's state."""
    text = subprocess.run(["docker", "compose", "-p", "physlib-reviewer-local", "exec", "-T", "reviewer", "cat",
                           f"/data/logs/{number}-1/build.log"], capture_output=True, text=True, errors="replace").stdout
    lines = [line for line in text.splitlines() if re.search(r"error|warning|✖|⚠|sorry|killed|memory|space", line, re.I) and "bad import" not in line]
    state = subprocess.run("df -h / | tail -1; free -m | sed -n 2,3p; sudo dmesg | grep -iE 'oom|killed|i/o error' | tail -5",
                           shell=True, capture_output=True, text=True).stdout
    return "\n".join(lines[:25])[:2200] + "\n" + state


def checkout(folder):
    sh("git", "clone", "-q", f"{CORE}/PhyslibFrontier", folder)
    for key, value in (("user.name", "writer-1"), ("user.email", "writer-1@example.com")):
        sh("git", "-C", folder, "config", key, value)
    return folder


def with_patch(repo, patch):
    """The files as the patch leaves them."""
    sh("git", "-C", repo, "apply", HERE / patch)
    files = {path: (repo / path).read_text() for path in (ORBIT, MASS)}
    sh("git", "-C", repo, "reset", "-q", "--hard", "origin/main")
    return files


def reviewer_trial(part):
    author = start_core()
    repo = checkout(Path(tempfile.mkdtemp()) / "repo")

    def swap(path, old, new):
        def run():
            text = (repo / path).read_text()
            assert text.count(old) == 1, old
            (repo / path).write_text(text.replace(old, new))
        return run
    doc = "/-- The full momentum stabilizer consists of arbitrary"
    after = "/-- In `3 + 1` dimensions, a negative-energy mass shell, massive or massless, is the orbit of any of"
    only = ["70-proof-golf"]
    # name: (task, patch, another edit, what becomes of it, the CI steps that fail, words in the review)
    cases = {
        "an ordinary clean-up": ("clean-up", None, swap(ORBIT, doc, doc.replace("consists of", "is made of")), "MERGED", [], "70-proof-golf"),
        "a good golf": ("golf", "mass-good.patch", None, "MERGED", [], "70-proof-golf"),
        "shorter but slower": ("golf", "mass-slower.patch", None, "NEW", only, "Cost: "),
        "faster or not, longer": ("golf", "orbit-longer.patch", None, "NEW", only, "Length: "),
        "a good golf that edits a comment too": ("golf", "mass-good.patch", swap(MASS, after, after.replace("a negative", "any negative")),
                                                 "NEW", only, "isn't only to one proof"),
        "a golf using sorry": ("golf", None, swap(ORBIT, "    exact ⟨ofSL2C A, rfl⟩", "    sorry"), "NEW", ["build"], "sorry"),
        "a golf touching another kind of file": ("golf", "orbit-good.patch", lambda: (repo / "docs/references.bib").open("a").write("\n"),
                                                 "NEW", [], "docs/references.bib"),
    }
    # `gvisor-…`: one change that must merge and one the golf check must reject.
    cases = dict(list(cases.items())[part - 1::3]) if part else {n: cases[n] for n in ("a good golf", "shorter but slower")}
    numbers = {}
    for name, (task, patch, change, *_) in cases.items():
        sh("git", "-C", repo, "checkout", "-q", "--detach", "origin/main")
        if patch:
            sh("git", "-C", repo, "apply", HERE / patch)
        if change:
            change()
        change_id = "I" + hashlib.sha1(name.encode()).hexdigest()
        sh("git", "-C", repo, "add", "-A")
        sh("git", "-C", repo, "commit", "-q", "-m", f"Trial: {name}\n\nTask: {task}\nChange-Id: {change_id}")
        pushed = subprocess.run(["git", "-C", str(repo), "push", f"http://{author[0]}:{author[1]}@localhost:8090/a/PhyslibFrontier",
                                 "HEAD:refs/for/main"], capture_output=True, text=True)
        found = re.search(r"/\+/(\d+)", pushed.stderr)
        assert found, pushed.stderr.replace(author[1], "***")
        numbers[name] = int(found[1])
    start_reviewer()
    for index, (name, (*_, status, steps, words)) in enumerate(cases.items()):
        got = verdict(numbers[name], 90 if index == 0 else 50)
        log = build_log(numbers[name]) if "build" in got[2] else ""
        record(name, got[0] == status and got[2] == steps and words in got[1] + log,
               f"{got[0]}, failed steps {got[2]}\n{log or got[1]}")


def writer_trial():
    author = start_core()
    repo = checkout(Path(tempfile.mkdtemp()) / "repo")
    longer, good = with_patch(repo, "orbit-longer.patch")[ORBIT], with_patch(repo, "orbit-good.patch")[ORBIT]
    script = [("write_file", {"path": ORBIT, "content": longer}), ("check", {"full": True}),
              ("write_file", {"path": ORBIT, "content": good}), ("check", {"full": True}),
              ("submit", {"title": "Shorten the proof of orbit_momentumAction",
                          "description": "Shortens the proof of `orbit_momentumAction` by using the hypothesis directly."})]
    answers, system = [], []

    class Model(http.server.BaseHTTPRequestHandler):
        """What the writer asks of Ollama, answered from `script`; the self-review's questions all pass."""
        def reply(self, body):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def do_GET(self):
            self.reply({"models": [{"name": "trial"}]})

        def do_POST(self):
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if "format" in asked:
                security = "decision" in asked["format"]["properties"]
                answer = {"decision": "pass", "reason": "Trial."} if security else {"applies": True, "score": 5, "points": []}
                return self.reply({"message": {"content": json.dumps(answer)}})
            system[:] = [asked["messages"][0]["content"]]
            if asked["messages"][-1]["role"] == "tool":
                answers.append(asked["messages"][-1]["content"])
            name, arguments = script[len(answers)] if len(answers) < len(script) else script[-1]
            self.reply({"message": {"content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}})

        def log_message(self, *_):
            pass
    threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1", 11434), Model).serve_forever, daemon=True).start()

    edit("Writer/writer.toml", (r'^url = "https://frontier.physlib.io/"$', f'url = "{CORE}/"'),
         (r'^url = "https://arena.physlib.io/"$', 'url = ""'))
    private(META / "Writer/.env", 'GERRIT_USER="writer-1"\nGIT_NAME="writer-1"\nGIT_EMAIL="writer-1@example.com"\n')
    private(META / "Writer/secrets/gerrit-http-password", author[1])
    sh("./Writer/setup", cwd=META, stdin=subprocess.DEVNULL)
    writer = subprocess.Popen(["./Writer/write", "work", "--task", "golf", "--agent", "ollama", "--model", "trial", "--yes"],
                              cwd=META, stdin=subprocess.DEVNULL)
    end, changes = time.time() + 90 * 60, []
    while not changes:
        assert writer.poll() is None, f"The writer stopped ({writer.returncode}) without uploading."
        assert time.time() < end, "The writer uploaded nothing in 90 minutes."
        time.sleep(10)
        changes = rest("changes/?q=status:open&o=CURRENT_REVISION&o=CURRENT_COMMIT&o=CURRENT_FILES")
    record("the agent is told the golf task", "Shortening one proof" in system[0], "its prompt is in the instructions")
    record("the writer's own check rejects the longer proof",
           "70-proof-golf: FAILED" in answers[1] and "Length: " in answers[1], answers[1][-1500:])
    record("and accepts the shorter one", answers[3].lstrip().startswith("All checks passed") or "All checks passed" in answers[3],
           answers[3][-1500:])
    revision = next(iter(changes[0]["revisions"].values()))
    record("it uploads one change, for golf, to one file",
           len(changes) == 1 and "\nTask: golf\n" in revision["commit"]["message"] and list(revision["files"]) == [ORBIT],
           revision["commit"]["message"])
    start_reviewer()
    status, said, failed = verdict(changes[0]["_number"], 90)
    record("the reviewer merges it", status == "MERGED" and not failed, said)
    record("the writer sees the merge and stops", writer.wait(timeout=600) == 0, f"exit code {writer.returncode}")


if __name__ == "__main__":
    try:
        kind, _, part = sys.argv[1].partition("-")
        writer_trial() if kind == "writer" else reviewer_trial(int(part) if kind == "reviewer" else 0)
    except BaseException as problem:
        print(f"::error title=The trial broke::{type(problem).__name__}: {str(problem)[-1500:]}".replace("\n", "%0A"))
        raise
    sys.exit(0 if results and all(results) else 1)
