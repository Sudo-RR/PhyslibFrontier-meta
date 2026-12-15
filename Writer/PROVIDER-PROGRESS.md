# Writer progress

## 2026-12-15

* Audited 05f97e3 and documented the initial proposal in bdfa39e.
* User approved implementation with narrower scope. The [revised plan](PROVIDER-PLAN.md) supersedes the broader proposal. Keep the existing sandbox and review workflow. Use Codex for both writing and local review.
* Implemented explicit Codex selection for writing and local review with the existing ToolServer, task permissions, sandbox callbacks, checks, retries and submission path. No server or sandbox changes.
* CLI 0.166.0 with ChatGPT initially advertised patching and delegation despite disabled shell features. Restricted the bundled model presets and pinned the tested CLI. Synthetic subscription tests then confirmed Writer MCP submission and structured review. No real project content or Gerrit requests were used in those tests.
* Nine tests passed with WRITER_TEST_CODEX=1 on Windows, including real CLI tool inventory against a loopback model, authenticated MCP calls, denial of out-of-scope edits, mocked sandbox dispatch and a simulated no-upload round. The Windows test harness substitutes the POSIX lock module for import only.
* Docker was unavailable. A full POSIX run against Core with real Lean CI and a real paper remains unverified. PDF extraction provides text and can lose diagrams or layout. The existing writable sandbox mount and upload-on-stall behavior remain unchanged.
