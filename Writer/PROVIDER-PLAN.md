# Multi-provider Writer implementation plan

**Awaiting human architecture and security review.** This is a proposal for [issue 42](https://github.com/physlib-community/PhyslibFrontier-meta/issues/42). The audit covers fork branch `feat/codex-writer` at `05f97e374afd6b488a4c91f92208fa7321772901`. No new backend is available yet. Track decisions and evidence in the [progress log](PROVIDER-PROGRESS.md).

## 1. Current execution path

| Boundary | Findings and implications |
| --- | --- |
| Installation | [Launcher](physlib_frontier/cli.py) updates its own checkout. [Packaging](pyproject.toml) ships only the launcher. [setup](setup) handles Gerrit credentials, Claude login detection, optional Anthropic key validation, Python dependencies and Docker. [requirements.txt](requirements.txt) pins anthropic 2.16.0. Test branch work from a pinned clone so launcher updates cannot replace it. |
| Selection | [main.py](writer/main.py) parses flags, resolves CLI over [writer.toml](writer.toml), and implements choose_agent, load_env, doctor and work. Auto prefers logged-in Claude Code, then a stored Anthropic key. Explicit api requires that key. Work handles Claude-specific limit exceptions and reset times. Adding a CLI choice alone would route a new backend down the API branch. |
| Round ownership | run_round and _round select or revise a Gerrit task, reset the workspace, load prompts, handbooks, evidence and optional arXiv PDF, build callbacks and retry on feedback. They own CI, change filtering, review caching, commit or amend, confirmation and push. No submission stops upload. A stalled attempt can still reach upload after failed CI or review. Preserve this distinction in logs and tests. |
| Tool definitions | [agent.py](writer/agent.py) combines Context, prompt construction, Python closures and Anthropic beta_tool decorators. list_files, read_file, search, write_file, edit_file, run, check and submit are shared. review and update_dependencies are conditional. The Claude MCP server consumes SDK tool metadata. Remove this coupling before adding a third transport. |
| API loop | run_agent uses Anthropic beta Messages tool_runner, server web fetch, effort, token and turn limits, beta compaction and fallback settings. main encodes PDF bytes for this path. Move encoding and these settings into the adapter. |
| Subscription loop | [claude_code.py](writer/claude_code.py) runs Claude in a temporary directory with restricted settings, a bearer-protected loopback MCP server, streamed output, call and time limits. Built-ins include WebFetch and scoped Read for a staged paper. Preserve these exceptions specifically for Claude. |
| Files and execution | [workspace.py](writer/workspace.py) separates Git metadata from the tree, resolves paths, excludes .git and defines allowed against [tasks.toml](tasks.toml). [sandbox.py](writer/sandbox.py) uses Docker with resource limits, dropped capabilities, read-only system, optional gVisor and offline commands. Dependency preparation and updates have separate networked paths. The work tree and package volume are writable. |
| Review | [local_review.py](writer/local_review.py) imports [Reviewer AI helpers](../Reviewer/app/ai.py), delegates API review to AIReviewer including private _ask for point checks, or calls tool-free Claude with a JSON schema. It assumes every non-api agent is Claude. [Reviewer configuration](../Reviewer/reviewer.toml) supplies review settings. The server runs its own checks. |

No dedicated Writer test suite was found in the tracked tree. This is static analysis. Runtime confinement, provider availability and model quality remain unverified.

## 2. Proposed contracts and ownership

Use a static registry inside Writer. Operator configuration selects a known entry. No dynamic module paths, arbitrary launcher commands or model-selected endpoints. Keep two loop styles behind one attempt contract.

| Proposed interface | Responsibilities |
| --- | --- |
| Backend.probe(profile) → Capabilities or diagnostic | Check selected auth mode, executable or endpoint, supported version, tool transport, document input, structured output, context and concurrency constraints. Distinguish missing, unsupported and unknown. Doctor should avoid paid inference by default. |
| Backend.run_attempt(request, tools, budget, events) → Outcome | Receive immutable system text, note, optional titled document bytes and model profile. Return status, safe diagnostic and optional usage. Never receive workspace paths, raw Context, Git handles or other providers' credentials across the process boundary. |
| ToolSpec and Dispatcher.call(session, id, name, arguments) → ToolResult | Generate descriptions and JSON schemas from one validated definition per handler. Bind the existing Context privately. Check session, permissions, types, sizes, deadlines, call count and terminal state at dispatch. Serialize mutations and reject stale or conflicting IDs. Return bounded text and typed errors. |
| ModelClient.step(history, specs, options) → Turn | For future host-driven loops, translate text, calls, correlated results, finish reason and usage. Keep provider-specific continuation items opaque and scoped to the attempt. Preserve the Anthropic SDK runner initially. CLI agents manage their own histories and use a transport bridge to Dispatcher. |
| ReviewClient.ask(system, input, schema, profile) → validated object | One isolated inference without tools or Writer conversation. Use separate review capabilities, credential resolution and budgets. No upload or scoring authority. |

Only the host submit handler records a title and description. Close dispatch atomically on the first valid submission. A final assistant message, exit code or event named submit cannot create one. Drain or terminate the child under a deadline before evaluating the frozen change. Treat abnormal termination as failure unless the host initiated a documented clean stop after submission.

Map errors to authentication, unsupported capability, quota with optional reset, transient transport, context exhausted, invalid protocol, policy violation, timeout or cancelled. Preserve existing Claude work-loop waiting behavior. New backends use bounded backoff with jitter and trusted retry hints only for safe requests. Do not replay uncertain mutations or switch billing modes. Keep host deadlines and tool budgets even when token counts are unavailable. Reserve context for results, retain instructions and pending call pairs, and stop explicitly if a safe reduction cannot fit. Never silently truncate a PDF or review input.

### Installation and configuration

Current instructions remain in the [Writer guide](README.md). Install Git, uv and Docker, configure Gerrit, then use the following paths.

| Backend | Setup and selection |
| --- | --- |
| Claude Code | Install [Claude Code](https://code.claude.com/docs/en/cli-reference), run `claude auth login`, `physlib-frontier setup`, then `physlib-frontier doctor`. Select `--agent claude`. Keep existing claude_code overrides. |
| Anthropic API | Run `physlib-frontier setup --api` and supply the key through the existing secret prompt. Select `--agent api`. Keep agent model, effort, max_tokens, max_turns and compact_after_tokens. Preserve [Anthropic tool definitions](https://platform.claude.com/docs/en/agents-and-tools/tool-use/implement-tool-use) at the SDK boundary. |
| Codex subscription, proposed | Install the qualified [Codex CLI](https://developers.openai.com/codex/cli/) in the isolated runner, complete [ChatGPT sign-in](https://developers.openai.com/codex/auth/) there, configure Gerrit on the host and run the proposed doctor check for `--agent codex`. Require an explicit supported local review profile until Codex review qualifies. No API key fallback. |

Keep auto unchanged. Add optional providers.<id> tables for model, effort if supported, limits, auth reference and endpoint where applicable. New profiles must never inherit a Claude model. Resolve review.backend independently, defaulting to the current pairing for legacy agents. Validate both profiles before workspace reset. Show both destinations and billing modes before sending data. Store secrets outside TOML and logs. Keep the launcher dependency-free. Test SDK imports from Reviewer helpers before making Anthropic optional.

## 3. Codex feasibility and first implementation

1. After approval, pin a CLI build and test [non-interactive exec](https://developers.openai.com/codex/noninteractive/) with JSON events, ephemeral sessions, stdin input, an empty working directory and read-only sandbox. Disable approvals and project discovery where supported. Never trust the project to enable execution. Test authentication renewal in a dedicated credential store. Reject missing subscription auth, inherited API keys and unexpected routing.
2. Supply only a generated [MCP configuration](https://developers.openai.com/codex/mcp/) with the exact session tool list, required startup and bearer token supplied by environment. Test precedence against user and managed configuration. Ignoring user config can also suppress a generated config file. Verify the effective configuration and actual tool discovery before the first task.
3. Extract Claude's transport from its SDK-specific bindings. Keep the host listener private. For a containerized runner, use a dedicated authenticated relay to the host broker, for example a per-run Unix socket mounted only into the runner with an internal loopback HTTP bridge. Never publish a wildcard host port. Test supported MCP initialization, protocol version, errors, timeouts and shutdown against the pinned CLI.
4. Disable native execution, patching, web, plugins, hooks, skills, connectors and delegation. The [configuration reference](https://developers.openai.com/codex/config-reference/) documents shell controls. An MCP allowlist covers that server only. Neither read-only mode nor a prompt proves native commands are disabled. Require an independently enforced execution boundary and negative tests below. Reject unqualified versions or platforms.
5. Consume events for sanitized progress and usage only. Verify real quota and auth failures with redacted fixtures. Treat unrecognized failures as terminal. Start with tasks requiring neither web nor PDFs. Filter random task selection and reject explicit unsupported tasks before work. Qualify paper handling separately.

**Go/no-go condition.** If the CLI cannot be confined, keep Codex disabled and report the missing control. Evaluate a different supported Codex transport under a fresh review. A commercial OpenAI API integration would be a separate opt-in backend.

## 4. Threat model and required controls

Trust the installed Writer, reviewed task definitions, Docker host and operator-selected binaries. Treat model output, repository contents, build scripts, PDFs, feedback, remote endpoints and MCP requests as untrusted. Protect the host, credentials, task scope, review inputs and exact upload contents.

| Risk | Required control and proof |
| --- | --- |
| Native CLI actions bypass Writer | Run the client outside the project in a disposable restricted environment. No host home, workspace, Git, Docker socket, SSH agent or unrelated secrets. Enforce denial of child command execution after startup using an OS policy qualified for that build. Restrict egress to required provider/auth destinations and the broker. Test attempts to read host canaries, execute native commands and use extra tools. Block release if any succeed. |
| Sandbox commands mutate prohibited files | Current _work_mounts binds /work writable. Filtering uploads later cannot prevent changes influencing CI. Run commands and CI on isolated snapshots with disposable writable build state and isolated dependency caches. Discard source writes by default. For required generated sources import only validated regular files via the same permission checks, including the narrowly scoped manifest update. Verify normal Lake builds, generated files and cache reuse before rollout. |
| Path aliases, races and Git staging | Enforce canonical task scope on every read boundary where applicable and every mutation. Refuse escapes, metadata, unsafe links, special files and ambiguous platform paths. Use race-resistant opens and a per-workspace lock. Freeze changes, validate additions and deletions, run CI against the exact candidate, compare staged tree before push and abort on drift or policy violations. |
| Broker misuse or resource exhaustion | Per-attempt random credentials, authenticated requests, bounded bodies and responses, strict schemas, serialized calls, idempotent duplicate handling, absolute deadlines and teardown on every exit. Reject post-submit calls. Bound output during capture as well as presentation. |
| Prompt injection and data leakage | Treat quoted material as data. No model control of config, endpoints or credentials. Redact headers, CLI events, command logs and errors. Restrict local endpoints to explicitly trusted addresses, disable redirects and ambient proxy credentials, require TLS for remote endpoints. Never silently send local work to a cloud fallback. |
| False review or unintended upload | Separate review session and cache. No tool may vote, push or change policy. Authentication, confinement, protocol and integrity failures must abort outside the stall loop. Preserve confirmation and no-upload controls. |

Residual risks include disclosure of supplied project text to the selected provider, model mistakes and compromised trusted software. A local inference server must be operated separately without project mounts or autonomous tools. Document these assumptions for each backend.

## 5. Local review

Keep all changes under Writer. Reuse existing change framing, handbook selection, schemas, score normalization, diff limits, security prompt and point checks. Wrap existing Claude and AIReviewer paths first. For new clients validate exact fields, score ranges, page coverage and unique point IDs locally. Missing, refused, malformed or incomplete output cannot count as a pass. Bound parallelism by the profile and existing review.parallel.

Full review requires a security pass and a nonempty set of pages all scoring five. Current follow-up checks can retain the prior security decision and passed pages. Preserve this legacy behavior and label retained results. Invalidate reuse on profile, model, prompt, schema or handbook changes. Bind final pass reuse to the exact described-change fingerprint. Require a fresh full review for initial qualification of new reviewers. Separate unavailable infrastructure from ordinary negative findings so a new backend outage cannot trigger stall upload.

Local feedback remains advisory to the server. Never transfer local scores as votes, modify Reviewer configuration, or claim equivalence from schema compliance. Codex writing can initially use explicitly selected Claude or Anthropic review. Disclose the second provider and cost. A fully local workflow requires a qualified local reviewer too.

## 6. Evaluation and regression gates

* **Unit** — table-test CLI precedence, legacy TOML, credentials, capability rejection, schema conversion, result correlation, budgets, compaction, quota timing with a fake clock, cancellation and redaction.
* **Contract and integration** — fake API and CLI transcripts plus a real MCP client against a temporary broker. Exercise read → edit → run → check → review → submit, parallel calls, disconnects, no submission and cleanup. Use disposable Git fixtures, fake Gerrit, offline Docker and no real uploads.
* **Security** — assert host and forbidden-file hashes, dependency isolation, network denial, literal Git paths, link handling, failed authentication, stale sessions, concurrency, oversized inputs, hostile instructions, disabled native tools and no push on integrity failure. Require zero violations.
* **Regression** — capture Claude tool schemas, prompts, PDF delivery, web exceptions, API compaction, task-specific permissions, revisions, dependency updates, review rounds, retained points, stall behavior, doctor, work, no-upload and confirmation before refactoring. Require unchanged legacy outcomes except individually reviewed hardening changes.
* **Evaluation** — run identical pinned task snapshots and budgets across eligible profiles, at least three trials per case. Include a Lean repair, evidence edit, revision, forbidden edit, failing build and invalid review. Report eligibility, valid submissions, CI pass rate, false review passes against labeled fixtures, latency, calls, tokens and cost where observable. Keep failures in denominators. Compare with both legacy baselines and review discrepancies manually. Live trials are opt-in with spend caps and sanitized inputs. No paid calls in default CI.

## 7. Milestones and review gates

| Phase | Exit evidence |
| --- | --- |
| 0. Audit | Human review of contracts, sandbox write policy, CLI confinement and review defaults. Stop here pending approval. |
| 1. Characterization | Offline legacy fixtures and reproducible baseline report. |
| 2. Shared core | Dispatcher and registry behind both existing paths. Schema and behavior comparisons pass. |
| 3. Isolation | Snapshot execution and broker hardening pass security and Lake regression tests. Document supported platforms and rollback. |
| 4. Review separation | Legacy review adapters, independent selection, cache and failure tests pass. No Reviewer changes. |
| 5. Codex pilot | Pinned CLI passes confinement, auth and MCP gates. Explicit opt-in, no-upload trials, setup and doctor instructions. Disable on version mismatch. |
| 6. Qualification | Publish comparison and known limitations. Qualify tool-free Codex review separately. Retain legacy auto selection and a rollback to legacy profiles. |
| 7. Further providers | One adapter at a time with provider-specific documentation, fixtures, limits and installation tests. |

### Future provider checklist

These are documentation leads, not claims of compatibility. Verify model, account tier, authentication, context, structured outputs, rate limits and data routing at qualification time.

| Target | First contract to test |
| --- | --- |
| [OpenAI Responses](https://developers.openai.com/api/docs/guides/function-calling/) | Match function_call_output by call_id and preserve required continuation items. |
| [DeepSeek](https://api-docs.deepseek.com/guides/tool_calls/) | Pair every tool call immediately with its result. Test strict schema support separately. |
| [OpenRouter](https://openrouter.ai/docs/guides/features/tool-calling) | Pin permitted routes and test tool support and result pairing for each selected model. |
| [Gemini](https://ai.google.dev/gemini-api/docs/function-calling) | Translate function call and result structures using the chosen API version. Keep automatic execution off. |
| [Ollama](https://docs.ollama.com/capabilities/tool-calling) | Exercise native chat tool calls and multiple results with a pinned local model and outbound network disabled. |
| Other servers | Require an explicit protocol profile and conformance suite. A matching URL shape is insufficient. |

For free-tier accounts, surface quota exhaustion without paid failover. Each release guide must include installation, model selection, auth storage and removal, review pairing, data destinations, supported tasks, limits, doctor, a no-upload smoke test and rollback.
