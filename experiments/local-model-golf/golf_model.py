"""golf_model.py <lemma number>: can a local model golf this lemma, judged by Reviewer/Proof-Golf/check's own criteria?

The lemmas are ones a person golfed in Physlib and the check accepts, so an acceptable golf is known to exist. The model
sees the old proof and the text before it, never the person's golf. Three arms, each stopping at its first success:
`stock` (fixed one-line tactics, no model), `plain` (the model without thinking) and `thinking`.
Runs scope, statement, length and efficiency only; a winner still needs the whole check.
"""
import importlib.machinery, importlib.util, json, re, sys, tempfile, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
loader = importlib.machinery.SourceFileLoader("check", str(HERE.parents[1] / "Reviewer/Proof-Golf/check"))
check = importlib.util.module_from_spec(importlib.util.spec_from_loader("check", loader))
loader.exec_module(check)
check.passed = lambda *_: None

PROJECT = Path("project").resolve()
URL = "http://127.0.0.1:8080/v1/chat/completions"
STOCK = ["simp", "grind", "aesop", "simp_all", "fun_prop", "norm_num"]
ARMS = {"plain": dict(attempts=6, max_tokens=1200, thinking=False), "thinking": dict(attempts=2, max_tokens=6000, thinking=True)}
MODEL_SECONDS = 45 * 60
FORBIDDEN = re.compile(r"\b(sorry|admit|native_decide|axiom|run_tac|run_cmd|unsafe|set_option|implemented_by|IO)\b|#")

RULES = """You shorten Lean 4 proofs that use Mathlib. You get one lemma with its working proof. Write a replacement proof that:
1. proves exactly the same statement and compiles with no errors or warnings;
2. has strictly fewer tokens (each name, number or symbol is a token; spaces, line breaks and comments don't count);
3. costs Lean strictly less work, so avoid replacing precise steps with heavy automation.
Good moves: remove steps that aren't needed, merge rewrites, use a lemma directly as a term, drop unused simp arguments.
Answer with only the new proof in one ```lean block, starting with `:=`. Don't repeat the statement. No sorry."""


def proof_in(answer: str) -> str:
    """The proof in the model's answer, from `:=` on."""
    blocks = re.findall(r"```(?:lean4?)?[^\n]*\n(.*?)```", answer, re.S)
    text = (blocks[-1] if blocks else answer).replace("\r", "").strip()
    if re.match(r"(@\[|private |protected |lemma |theorem )", text) and (found := re.search(r":=\s*by\b", text)):
        text = text[found.start():]
    if text.startswith(":="):
        return text
    return ":= " + text if re.match(r"(by|fun)\b", text) else ":= by\n  " + text.replace("\n", "\n  ")


def judge(golf: dict, before: str, proof: str) -> tuple[bool, str]:
    if FORBIDDEN.search(proof):
        return False, "Forbidden: the proof uses sorry, an axiom, an option or a command."
    if proof.split() == golf["original"].split():
        return False, "Same: that is the old proof unchanged."
    old, new = golf["statement"] + golf["original"], golf["statement"] + proof
    with tempfile.TemporaryDirectory() as folder:
        for name, text in (("old", before), ("new", before.replace(old, new))):
            path = Path(folder, name, golf["file"])
            path.parent.mkdir(parents=True)
            path.write_text(text, encoding="utf-8")
        try:
            found = check.compare(PROJECT, golf["file"], Path(folder, "old"), Path(folder, "new"))
        except check.Rejected as problem:
            return False, str(problem).replace(folder, "")[:1500]
        except Exception as problem:     # a timeout
            return False, f"Error: {type(problem).__name__}"
    return True, f"{found['original']}->{found['replacement']} tokens, {min(found['original_heartbeats'])}->{max(found['replacement_heartbeats'])} heartbeats"


def ask(messages: list, max_tokens: int, thinking: bool, seed: int, timeout: float) -> tuple[str, dict]:
    body = dict(messages=messages, max_tokens=max_tokens, temperature=0.6, seed=seed,
                chat_template_kwargs={"enable_thinking": thinking})
    request = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as reply:
        reply = json.load(reply)
    return reply["choices"][0]["message"].get("content") or "", reply["usage"]


def model_arm(golf: dict, before: str, deadline: float, attempts: int, max_tokens: int, thinking: bool) -> list:
    context = before[:before.index(golf["statement"] + golf["original"])][-2500:]
    messages = [{"role": "system", "content": RULES}, {"role": "user", "content":
                f"The file just before the lemma:\n```lean\n{context}\n```\n\nThe lemma ({golf['original_tokens']} proof tokens):\n"
                f"```lean\n{golf['statement']}{golf['original']}\n```"}]
    tried, rows = {}, []
    for attempt in range(attempts):
        left, begin = deadline - time.time(), time.time()
        if left < 60:
            rows.append(dict(ok=False, why="Out of time"))
            break
        try:
            answer, usage = ask(messages, max_tokens, thinking, attempt, left)
        except OSError as problem:
            rows.append(dict(ok=False, why=f"No answer: {problem}"))
            break
        wrote = time.time() - begin
        if not answer.strip():
            rows.append(dict(ok=False, why="No answer: ran out of tokens while thinking", seconds=round(wrote), tokens=usage["completion_tokens"]))
            continue
        proof = proof_in(answer)
        repeat = proof in tried
        ok, why = (False, "Repeat: you already tried that. " + tried[proof]) if repeat else judge(golf, before, proof)
        tried.setdefault(proof, why)
        rows.append(dict(ok=ok, why=why, proof=proof, seconds=round(wrote), tokens=usage["completion_tokens"]))
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
        if ok:
            break
        messages += [{"role": "assistant", "content": f"```lean\n{proof}\n```"},
                     {"role": "user", "content": f"Rejected by the checker:\n{why}\n\nTry a different proof."}]
    return rows


def notice(title: str, text: str) -> None:
    print(f"::notice title={title}::" + text.replace("%", "%25").replace("\n", "%0A"), flush=True)


def main() -> None:
    golf = json.loads((HERE / "lemmas.json").read_text(encoding="utf-8"))[int(sys.argv[1])]
    today = (PROJECT / ".lake/packages/Physlib" / golf["file"]).read_text(encoding="utf-8")
    human = golf["statement"] + golf["human"]
    assert today.count(human) == 1, "the lemma has changed in Physlib"
    before = today.replace(human, golf["statement"] + golf["original"])
    # The known golf must pass here, or a rejection of the model's would mean nothing.
    ok, why = judge(golf, before, golf["human"])
    assert ok, why
    result = dict(lemma=golf["lemma"], human=why)
    with ThreadPoolExecutor(2) as pool:
        verdicts = list(pool.map(lambda tactic: judge(golf, before, f":= by {tactic}"), STOCK))
    result["stock"] = [f"{tactic}: {why}" for tactic, (ok, why) in zip(STOCK, verdicts) if ok]
    deadline = time.time() + MODEL_SECONDS
    for arm, options in ARMS.items():
        rows = result[arm] = model_arm(golf, before, deadline, **options)
        notice(f"{arm} {golf['lemma']}", "\n".join(json.dumps({**r, "why": r["why"][:200]}, ensure_ascii=False) for r in rows))
    summary = {arm: dict(ok=any(r["ok"] for r in result[arm]), attempts=len(result[arm]),
                         why=[r["why"][:90] for r in result[arm]]) for arm in ARMS}
    notice(f"RESULT {golf['lemma']}", json.dumps({**result, **summary}, ensure_ascii=False))


if __name__ == "__main__":
    main()
