"""What a round spends: the model's tokens, and how much text each tool gives the agent, and gives it again.

Every backend reports each model call's (or session's) tokens here, for the agent's work ("agent") or the
self-review ("review"), and main.py adds the round's totals to Writer/.data/usage.jsonl, one JSON line a round:
numbers, the task and the model, never what was written or read. It stays on this computer.

Tokens are counted the same way for every backend: `input` is what the model read afresh, `cache_write` what it
read and kept, `cache_read` what it read again from the cache (much cheaper), and `output` what it wrote.
A session that ends without saying what it used (stopped at its time limit, say) isn't counted, and with the
Anthropic API backend, whose tools its library calls, neither are the tools.
"""

from __future__ import annotations

import json
import re
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

KINDS = ("input", "cache_write", "cache_read", "output")
_lock = threading.Lock()        # a self-review asks its questions at once
_tokens: dict[str, Counter] = defaultdict(Counter)
_tools: dict[str, Counter] = defaultdict(Counter)


def add(part: str, *, input=0, cache_write=0, cache_read=0, output=0) -> None:
    with _lock:
        _tokens[part].update(calls=1, input=input or 0, cache_write=cache_write or 0, cache_read=cache_read or 0,
                             output=output or 0)


def add_claude_code(part: str, result: dict) -> None:
    """From Claude Code's final result: every model it used, such as the small one that reads web pages."""
    for used in (result.get("modelUsage") or {}).values():
        add(part, input=used.get("inputTokens"), cache_write=used.get("cacheCreationInputTokens"),
            cache_read=used.get("cacheReadInputTokens"), output=used.get("outputTokens"))


def add_anthropic(part: str, usage) -> None:
    """From an Anthropic API message. Its own totals leave out summarising the conversation, a separate entry."""
    summaries = [i for i in getattr(usage, "iterations", None) or [] if i.type == "compaction"]
    for used in [usage, *summaries]:
        add(part, input=used.input_tokens, cache_write=used.cache_creation_input_tokens,
            cache_read=used.cache_read_input_tokens, output=used.output_tokens)


def add_openai(part: str, usage: dict | None) -> None:
    """From OpenAI's APIs and Codex, whose input count includes what came from the cache."""
    usage = usage or {}
    details = usage.get("prompt_tokens_details") or {}
    cached = usage.get("cached_input_tokens") or details.get("cached_tokens") or 0
    read = usage.get("input_tokens") or usage.get("prompt_tokens") or 0
    add(part, input=read - cached, cache_read=cached, output=usage.get("output_tokens") or usage.get("completion_tokens"))


class Session:
    """What one conversation's tools have given the agent (agents.base.ToolBox), to see what it is given again:

    - `characters`: how much text;
    - `repeat_calls`: calls the same as an earlier one that gave the same text;
    - `seen_before`: characters in lines the agent had been given already, by any tool. Some of it is needed, such
      as reading a file again after an edit, or once the conversation was summarised;
    - `carried`: each text's characters, once for every later tool call: about how much is sent to the model again
      because it stays in the conversation. Too much when the model makes several calls at once, or the
      conversation is summarised.

    `run` is split into Lean and everything else."""

    def __init__(self):
        self.answers: set[tuple] = set()
        self.lines: set[str] = set()
        self.given: Counter = Counter()

    def add(self, name: str, arguments: dict, text: str) -> None:
        if name == "run":
            lean = re.search(r"\blake (build|env|exe|lean)\b", str(arguments.get("command")))
            name = "run (lake)" if lean else "run (other)"
        answer = (name, json.dumps(arguments, sort_keys=True, default=str), text)
        # Without read_file's line numbers, which an edit shifts. Short lines (`end`, `simp`) say nothing.
        lines = [line for line in (re.sub(r"^\d+\t", "", line).strip() for line in text.split("\n")) if len(line) >= 20]
        with _lock:
            for tool, characters in self.given.items():
                _tools[tool]["carried"] += characters
            _tools[name].update(calls=1, characters=len(text), repeat_calls=int(answer in self.answers),
                                seen_before=sum(len(line) for line in lines if line in self.lines))
            self.given[name] += len(text)
            self.answers.add(answer)
            self.lines.update(lines)


def save(path: Path, **about) -> str | None:
    """Add what was spent since the last save to `path`, and start again from nothing. Says it in a line, or
    None if nothing was spent."""
    with _lock:
        tokens, tools = ({k: dict(v) for k, v in group.items()} for group in (_tokens, _tools))
        _tokens.clear()
        _tools.clear()
    if not tokens and not tools:
        return None
    line = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **about, "tokens": tokens, "tools": tools}
    with path.open("a") as log:
        log.write(json.dumps(line) + "\n")
    names = {"agent": "the agent", "review": "the self-review"}
    each = [f"{names.get(part, part)} read {used['input'] + used['cache_write'] + used['cache_read']:,} "
            f"({used['cache_read']:,} of them from the cache) and wrote {used['output']:,}" for part, used in tokens.items()]
    said = f"Tokens this round: {'; '.join(each) or 'the agent did not say'}."
    if tools:
        total = {k: sum(used.get(k, 0) for used in tools.values())
                 for k in ("calls", "repeat_calls", "characters", "seen_before")}
        said += (f" Tools gave the agent {total['characters']:,} characters, {total['seen_before']:,} of them in lines it "
                 f"had already seen; {total['repeat_calls']} of {total['calls']} calls repeated an earlier one.")
    return f"{said} Kept in {path}."
