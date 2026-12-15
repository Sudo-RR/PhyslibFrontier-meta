# Codex alongside Claude Code

[Issue 42](https://github.com/physlib-community/PhyslibFrontier-meta/issues/42) · [Progress](PROVIDER-PROGRESS.md)

The approved scope is one additional subscription backend. Keep the current Claude Code and Anthropic API paths, automatic selection order, task permissions, Docker sandbox, review scoring, retries and Gerrit upload rules. No provider framework or Reviewer changes.

1. Add explicit --agent codex and writer.toml selection. Check [ChatGPT login](https://developers.openai.com/codex/auth/) before starting work. Require only the usual Gerrit setup and Codex subscription. Never fall back to API billing.
2. Add a sibling to claude_code.py. Run [Codex exec](https://developers.openai.com/codex/noninteractive/) in a temporary directory. Pass the existing prompt and note, support paper content and public reference lookup. Reuse make_tools and the same authenticated [MCP](https://developers.openai.com/codex/mcp/) ToolServer. Only its submit callback can finish a change.
3. Disable local execution, direct file access tools, extra integrations and inherited configuration. Verify the effective tool surface with a real CLI and local mock service. Keep all commands on the same sandbox path as Claude. The existing writable sandbox mount and final upload filtering remain unchanged.
4. Run Codex local review in separate tool-free sessions with the existing security, page and follow-up schemas. Validate results. Keep the authoritative server fully independent.
5. Test login, tool restrictions, permitted and denied edits, sandbox dispatch, submission, review, failure handling and legacy selection. Document setup and record verification gaps. No PR or upstream push.
