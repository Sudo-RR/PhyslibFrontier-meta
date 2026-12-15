"""Codex CLI on a ChatGPT subscription, using Claude Code's Writer MCP server."""

from __future__ import annotations

import io
import json
import os
import subprocess
import tempfile
from functools import cache
from pathlib import Path

import claude_code


class CodexError(Exception):
    pass


class UsageLimit(claude_code.UsageLimit):
    pass


def _env() -> dict:
    # Keep CLI login and keyring access, never inherit API keys or endpoint overrides.
    return {k: os.environ[k] for k in (
        "HOME", "PATH", "USER", "LANG", "LC_ALL", "CODEX_HOME", "XDG_RUNTIME_DIR",
        "DBUS_SESSION_BUS_ADDRESS", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
    ) if k in os.environ}


def check_login() -> None:
    try:
        with tempfile.TemporaryDirectory() as folder:
            version = subprocess.run(["codex", "--version"], cwd=folder, env=_env(),
                                     capture_output=True, text=True, timeout=30)
            if version.stdout.strip() != "codex-cli 0.166.0":
                raise CodexError("Writer requires Codex CLI 0.166.0 for the tested tool restrictions.")
            result = subprocess.run(["codex", "login", "status"], cwd=folder, env=_env(),
                                    capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        raise CodexError("Install Codex CLI and run `codex login` with ChatGPT.") from None
    if result.returncode or "Logged in using ChatGPT" not in (result.stdout + result.stderr).splitlines():
        raise CodexError("Run `codex login` and sign in with ChatGPT. API-key login isn't supported.")
    _catalog()


@cache
def _catalog() -> str:
    # Model presets can re-enable patching, code mode and delegation even with
    # shell_tool disabled. Keep model capabilities but remove those tool presets.
    try:
        with tempfile.TemporaryDirectory() as folder:
            result = subprocess.run(["codex", "debug", "models", "--bundled"], cwd=folder, env=_env(),
                                    capture_output=True, encoding="utf-8", timeout=30, check=True)
        catalog = json.loads(result.stdout)
        if not catalog["models"]:
            raise CodexError("Empty Codex model catalog.")
        for model in catalog["models"]:
            model.update(apply_patch_tool_type=None, tool_mode=None, multi_agent_version=None,
                         supports_search_tool=False, use_responses_lite=False,
                         experimental_supported_tools=[], node_repl_disabled=True)
        return json.dumps(catalog)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        raise CodexError("Cannot configure restricted Codex tools. Check the Codex CLI version.") from None


def _exec(settings: dict, system: str, text: str, *, server=None, schema: dict | None = None) -> str:
    env = _env()
    with tempfile.TemporaryDirectory(prefix="physlib-frontier-codex-") as tmp:
        folder = Path(tmp)
        instructions = folder / "instructions.md"
        instructions.write_text(system, encoding="utf-8")
        catalog = folder / "models.json"
        catalog.write_text(_catalog(), encoding="utf-8")
        command = ["codex", "exec", "--strict-config", "--ignore-user-config", "--ignore-rules",
                   "--skip-git-repo-check", "--ephemeral", "--sandbox", "read-only", "--json",
                   "-c", "approval_policy='never'", "-c", "forced_login_method='chatgpt'",
                   "-c", "project_doc_max_bytes=0", "-c", "features.skip_host_skill_discovery=true",
                   "-c", f"model_catalog_json={json.dumps(str(catalog))}",
                   "-c", f"model_instructions_file={json.dumps(str(instructions))}",
                   "-c", "web_search='live'" if server else "web_search='disabled'"]
        for feature in ("shell_tool", "unified_exec", "view_image", "apps", "plugins", "hooks",
                        "multi_agent", "browser_use", "computer_use", "image_generation",
                        "shell_snapshot", "memories", "code_mode", "goals",
                        "default_mode_request_user_input"):
            command.extend(["--disable", feature])
        if settings.get("model"):
            command.extend(["--model", settings["model"]])
        if server:
            env["WRITER_MCP_TOKEN"] = server.token
            command.extend(["-c", 'mcp_servers.writer={url="' + server.url + '",required=true,'
                            'bearer_token_env_var="WRITER_MCP_TOKEN",default_tools_approval_mode="approve",'
                            'tool_timeout_sec=14400}'])
        if schema:
            (folder / "schema.json").write_text(json.dumps(schema))
            command.extend(["--output-schema", "schema.json"])
        timeout = settings.get("timeout_minutes", 240) * 60 if server else 1800
        try:
            result = subprocess.run([*command, "-"], cwd=folder, env=env, input=text,
                                    capture_output=True, encoding="utf-8", timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CodexError(f"Could not finish Codex session ({type(error).__name__}).") from None
        answer = ""
        completed = False
        for line in result.stdout.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if event.get("type") == "turn.completed":
                completed = True
            if event.get("type") == "turn.failed":
                message = str(event.get("error", {}))
                if claude_code._usage_limit(message) or "usage_limit_reached" in message:
                    raise UsageLimit("ChatGPT subscription limit reached")
                raise CodexError("Codex turn failed. Check your login, model and connection.")
            item = event.get("item", {})
            if event.get("type") == "item.completed" and item.get("type") == "agent_message":
                answer = item["text"]
        if result.returncode or not completed:
            if claude_code._usage_limit(result.stderr):
                raise UsageLimit("ChatGPT subscription limit reached")
            raise CodexError(f"Codex did not finish (status {result.returncode}). Check CLI version and login.")
        return answer


def _paper_tool(document):
    from anthropic import beta_tool
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(document[1]))

    @beta_tool
    def read_paper(page: int) -> str:
        """Read a page of the task's paper as text.

        Args:
            page: Page number, starting at 1.
        """
        if not 1 <= page <= len(pdf.pages):
            return f"Choose a page from 1 to {len(pdf.pages)}."
        return f"Page {page} of {len(pdf.pages)}\n" + pdf.pages[page - 1].extract_text()

    return read_paper


def run_agent(cfg, system, note, ctx, tools, document=None):
    settings = cfg.get("codex", {})
    if document:
        tools = [*tools, _paper_tool(document)]
        system += "\nUse read_paper for the PDF. Page numbers start at 1."
    system += "\nUse Writer MCP tools for all project operations. Call submit when finished."
    server = claude_code.ToolServer(tools, ctx.log, settings.get("max_tool_calls", 300))
    try:
        _exec(settings, system, note or "Start on the task.", server=server)
    finally:
        server.close()
    return ctx.submission


def review(settings, system, text, schema):
    import jsonschema

    answer = _exec(settings, system, text, schema=schema)
    try:
        value = json.loads(answer)
        jsonschema.validate(value, schema)
    except (ValueError, jsonschema.ValidationError):
        raise CodexError("Codex returned an invalid local review.") from None
    return value
