"""What a round spends: the model's tokens, and how much text each tool gives the agent.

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


def add_tool(name: str, arguments: dict, text: str) -> None:
    """A tool call and how many characters it gave the agent, with `run` split into Lean and everything else."""
    if name == "run":
        name = "run (lake)" if re.search(r"\blake (build|env|exe|lean)\b", str(arguments.get("command"))) else "run (other)"
    with _lock:
        _tools[name].update(calls=1, characters=len(text))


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
    return f"Tokens this round: {'; '.join(each) or 'the agent did not say'}. Kept in {path}."
