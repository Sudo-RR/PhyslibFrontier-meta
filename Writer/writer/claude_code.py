"""Run the writing agent with Claude Code, on your Claude subscription.

Claude Code runs the agent's loop and talks to Claude with your own login
(`claude auth login`), so the work counts against your subscription rather
than an API key. It gets none of its own tools for running commands or
editing files. Its only tools are the writer's, the same ones the API agent
uses (agent.make_tools), which this module serves to it over MCP on a local
port: commands still run in the sandbox with no network, and edits are still
refused for files the task may not change.

Claude Code runs in an empty folder of its own, never in the project. For a
paper, the PDF is put in that folder and Claude Code may read that one file.
It may also read web pages with its WebFetch tool, but only on the sites in
writer.toml's [web] sites and their subdomains; it is refused anything else.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent import web_sites

SERVER_NAME = "writer"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


class UsageLimit(Exception):
    """Claude Code says the subscription's usage limit is reached."""

    def __init__(self, message: str, resets_at: float | None = None):
        super().__init__(message)
        self.resets_at = resets_at


class ClaudeCodeError(Exception):
    pass


def login_status() -> dict | None:
    """What `claude auth status` reports, or None if Claude Code isn't installed."""
    claude = shutil.which("claude")
    if not claude:
        return None
    try:
        result = subprocess.run([claude, "auth", "status"], capture_output=True, text=True, timeout=60,
                                env=_subscription_env())
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, ValueError):
        return {"loggedIn": False}


def _subscription_env() -> dict:
    """The environment for Claude Code, without API credentials, so it uses the subscription login."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    # Commands such as a full build can take a long time; let one tool call run for up to 3 hours.
    env["MCP_TOOL_TIMEOUT"] = str(3 * 3600 * 1000)
    return env


# ------------------------------------------------------------ the tools, over MCP

class ToolServer:
    """A minimal MCP server (streamable HTTP, JSON responses) for the writer's tools.

    Listens only on 127.0.0.1, and every request must carry a random token,
    so other programs on the computer can't call the tools.
    """

    def __init__(self, tools: list, log, max_calls: int):
        self.tools = {tool.name: tool for tool in tools}
        self.log = log
        self.max_calls = max_calls
        self.calls = 0
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # quiet
                pass

            def do_GET(self) -> None:
                self.send_response(HTTPStatus.METHOD_NOT_ALLOWED)
                self.end_headers()

            do_DELETE = do_GET

            def do_POST(self) -> None:
                if self.path.split("?")[0] != "/mcp" or \
                        not secrets.compare_digest(self.headers.get("Authorization", ""), f"Bearer {server.token}"):
                    self.send_response(HTTPStatus.UNAUTHORIZED)
                    self.end_headers()
                    return
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    message = json.loads(self.rfile.read(min(length, 10_000_000)))
                except (ValueError, OSError):
                    self.send_response(HTTPStatus.BAD_REQUEST)
                    self.end_headers()
                    return
                messages = message if isinstance(message, list) else [message]
                replies = [r for r in (server.handle(m) for m in messages if isinstance(m, dict)) if r is not None]
                if not replies:
                    self.send_response(HTTPStatus.ACCEPTED)
                    self.end_headers()
                    return
                body = json.dumps(replies if isinstance(message, list) else replies[0]).encode()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_address[1]}/mcp"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.http.shutdown()
        self.http.server_close()

    def handle(self, message: dict) -> dict | None:
        method, ident = message.get("method"), message.get("id")
        if ident is None:  # a notification, such as notifications/initialized
            return None
        if method == "initialize":
            asked = (message.get("params") or {}).get("protocolVersion")
            result = {"protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                      "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "physlib-frontier-writer", "version": "1"}}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [{"name": t.name, "description": t.to_dict()["description"],
                                 "inputSchema": t.to_dict()["input_schema"]} for t in self.tools.values()]}
        elif method == "tools/call":
            params = message.get("params") or {}
            result = self.call(params.get("name"), params.get("arguments") or {})
        else:
            return {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Unknown method {method}"}}
        return {"jsonrpc": "2.0", "id": ident, "result": result}

    def call(self, name: str, arguments: dict) -> dict:
        tool = self.tools.get(name)
        if tool is None:
            return {"content": [{"type": "text", "text": f"No tool called {name}."}], "isError": True}
        with self.lock:  # one tool at a time: they share the project folder and the sandbox
            self.calls += 1
            if self.calls > self.max_calls and name != "submit":
                return {"content": [{"type": "text", "text": "You have used all your tool calls for this change. "
                                     "Call submit now, describing what you did and what is left."}], "isError": True}
            if name not in ("run", "check", "update_dependencies"):
                detail = arguments.get("path") or arguments.get("folder") or arguments.get("pattern") or ""
                self.log(f"  {name} {detail}".rstrip())
            try:
                text = tool.call(arguments)
            except Exception as error:  # noqa: BLE001 - reported to the agent, as with the API agent
                return {"content": [{"type": "text", "text": f"Error: {error}"}], "isError": True}
        return {"content": [{"type": "text", "text": str(text)}], "isError": False}


# ------------------------------------------------------------ running Claude Code

def _usage_limit(text: str) -> UsageLimit | None:
    if not re.search(r"usage limit|hit your limit|limit reached|rate limit", text, re.IGNORECASE):
        return None
    epoch = re.search(r"\|(\d{10})\b", text)
    return UsageLimit(text.strip()[:300], float(epoch[1]) if epoch else None)


def run_agent(cfg: dict, system: str, note: str, ctx, tools: list,
              document: tuple[str, bytes] | None = None) -> dict | None:
    """Run the agent with Claude Code until it submits. `document` is a PDF, as (title, bytes)."""
    claude = shutil.which("claude")
    if not claude:
        raise ClaudeCodeError("Claude Code isn't installed. Install it from https://claude.com/claude-code, "
                              "then sign in with `claude auth login`.")
    agent = cfg["agent"]
    settings = cfg.get("claude_code", {})
    server = ToolServer(tools, ctx.log, settings.get("max_tool_calls", 300))
    folder = Path(tempfile.mkdtemp(prefix="physlib-frontier-agent-"))
    try:
        (folder / "system-prompt.md").write_text(system)
        mcp = {"mcpServers": {SERVER_NAME: {"type": "http", "url": server.url,
                                            "headers": {"Authorization": f"Bearer {server.token}"}}}}
        (folder / "mcp.json").write_text(json.dumps(mcp))
        os.chmod(folder / "mcp.json", 0o600)
        kickoff = "Start on the task."
        allowed = [f"mcp__{SERVER_NAME}"]
        builtin = []
        # Web pages: only the listed sites. A rule names one host exactly, so each site gets a
        # second rule for its subdomains.
        sites = web_sites(cfg)
        if sites:
            builtin.append("WebFetch")
            allowed += [rule for site in sites for rule in (f"WebFetch(domain:{site})", f"WebFetch(domain:*.{site})")]
        if document:
            title, data = document
            (folder / "paper.pdf").write_bytes(data)
            kickoff += (f"\n\nThe paper, {title}, is the PDF ./paper.pdf in your working folder: read it with the "
                        "Read tool. It is the only file you may read that way; use the writer's tools for the "
                        "project.")
            allowed.append("Read(./paper.pdf)")
            builtin.append("Read")
        if note:
            kickoff += f"\n\nA note from the person running you:\n{note}"
        command = [claude, "-p", kickoff,
                   "--system-prompt-file", str(folder / "system-prompt.md"),
                   "--mcp-config", str(folder / "mcp.json"), "--strict-mcp-config",
                   "--tools", ",".join(builtin),
                   "--allowedTools", ",".join(allowed),
                   "--permission-mode", "dontAsk",
                   "--setting-sources", "",
                   "--no-session-persistence",
                   "--model", settings.get("model", agent["model"]),
                   "--effort", agent.get("effort", "high"),
                   "--output-format", "stream-json", "--verbose"]
        deadline = time.monotonic() + settings.get("timeout_minutes", 240) * 60
        process = subprocess.Popen(command, cwd=folder, env=_subscription_env(), stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
        final: dict | None = None
        try:
            for line in process.stdout:
                if time.monotonic() > deadline:
                    process.kill()
                    ctx.log("Claude Code ran past its time limit and was stopped.")
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "assistant":
                    for block in (event.get("message") or {}).get("content", []):
                        if block.get("type") == "text" and block.get("text", "").strip():
                            ctx.log(block["text"].strip())
                elif event.get("type") == "result":
                    final = event
        finally:
            if process.poll() is None:
                process.wait(timeout=30)
        errors = process.stderr.read() if process.stderr else ""
        if final and final.get("is_error"):
            limit = _usage_limit(str(final.get("result", "")))
            if limit:
                raise limit
            ctx.log(f"Claude Code stopped with an error: {str(final.get('result', ''))[:500]}")
        elif final is None:
            limit = _usage_limit(errors)
            if limit:
                raise limit
            if not ctx.submission:
                raise ClaudeCodeError(f"Claude Code exited without finishing (exit code {process.returncode}). "
                                      f"{errors.strip()[-800:]}")
        return ctx.submission
    finally:
        server.close()
        shutil.rmtree(folder, ignore_errors=True)
