# The writer

The writer runs an AI agent on your own computer to make changes to PhyslibFrontier, for the tasks in [`tasks.toml`](tasks.toml). It checks each change the same way the reviewer servers will, then uploads it to the Core server for review with your own account. It runs on a ChatGPT subscription through Codex, a Claude subscription through Claude Code, or an Anthropic API key.

## Use Codex with ChatGPT

Use a checkout of `feat/codex-writer` while this feature is on the fork. The auto-updating launcher below follows upstream main. Run these commands from the repository root in a POSIX environment (Linux, macOS or WSL) with Git, Docker, npm and Python 3.11 or later. Use the same Core account and HTTP token described below.

```sh
npm install -g @openai/codex@0.166.0
codex login
./Writer/setup
./Writer/write doctor --agent codex
./Writer/write work --agent codex --no-upload
```

Choose [Sign in with ChatGPT](https://developers.openai.com/codex/auth/). No Anthropic credentials or OpenAI API key are needed. Setup installs the Anthropic Python package for the existing tool definitions. Rerun setup on an older checkout to install the PDF reader and review validator. The first run above keeps the change local. **Running work again resets the workspace.** To upload a new round for review, omit `--no-upload`. Add `--loop` for continuous work.

Set `backend = "codex"` under `[agent]` in [writer.toml](writer.toml) to make it the default. Auto still selects Claude Code first and the Anthropic API second. The optional `[codex]` model applies to both writing and local review. Leave it unset for the CLI's bundled default. The same section controls the writing timeout and tool-call budget. Reduce `[review] parallel` if your subscription limits concurrent reviews. In loop mode an unknown quota reset is retried after 30 minutes.

[Codex exec](https://developers.openai.com/codex/noninteractive/) runs outside the project with ephemeral sessions, read-only mode, approvals disabled and user configuration ignored. Writer restricts the bundled model tool settings because model presets can otherwise expose native tools. Only the tested CLI version is accepted. Project reads, edits and commands use the existing authenticated Writer MCP tools. Public references use Codex web search. For paper tasks, `read_paper` extracts text by page from the downloaded PDF. Scans, diagrams and mathematical layout may be missing. Local review sends the change and review material to Codex separately without Writer tools or web access. The server performs its own independent review.

Run `Writer/.venv/bin/python -m unittest discover -s Writer/tests` for offline tests. Set `WRITER_TEST_CODEX=1` to also inspect the installed CLI's tool declarations against a loopback mock model. Repeat this check and a synthetic subscription submission and review before changing the CLI pin.

### Validation limits

Writer accepts **Codex CLI 0.166.0 only**. Other versions fail the login preflight because the tool restrictions depend on the CLI's bundled model settings. The [Linux validation log](PROVIDER-PROGRESS.md) covers a real no-upload cleanup on Ubuntu 24.04 with Docker. Upload and authoritative review were outside the test.

On a fresh Linux workspace, Docker may create `Writer/.data/workspace/.lake` as root when mounting packages. If Lean reports permission denied on `/work/.lake/config`, check that the Writer user owns the workspace's `.lake` directory. The validation also encountered a stalled Mathlib cache download. Inspect the actual diff and commit preview before uploading. A retry produced an inaccurate description and the final preview repeated the task trailer.

## Put your Claude subscription to work, in two lines

```sh
uv tool install git+https://github.com/physlib-community/PhyslibFrontier-meta#subdirectory=Writer
physlib-frontier work --loop
```

`work` first looks for a change the reviewers sent back (your own, then other people's that have had no activity for 3 days) and revises it using their feedback, uploading the fix as a new version of the same change; a change is revised at most 3 times, then left for a person. Otherwise it chooses a useful task (an open goal, a paper to link, a direction to apply, or a tidy-up), makes the change, checks it and uploads it. `--loop` keeps going, one change after another, until you press Ctrl-C. When your subscription's usage limit is reached, it waits until it resets and carries on. Leave out `--loop` to make just one change.

**You need:**
- [uv](https://docs.astral.sh/uv/getting-started/installation/), git, and Docker running (Docker Desktop on macOS and Windows).
- [Claude Code](https://claude.com/claude-code), signed in to your Claude subscription: `claude auth login`.
- An account on the Core server: sign in at https://frontier.physlib.io/ with GitHub, then make a token under **Settings → HTTP Credentials**: the form suggests a name (`writer`) and a lifetime (180 days), so just click **Generate** and copy it. The first run asks for your username and that token, then builds the sandbox (a few minutes, once).

**It keeps itself up to date.** `physlib-frontier` is only a launcher: it keeps a clone of this repository in `~/.physlib-frontier` and brings it up to date from `main` before every run and every round of `--loop`, the same way the Core, Arena and reviewer servers update themselves. So the writer, its tasks and the reviewers' rules it works to are always the latest. Updates are fast-forward only: if you edit files in the clone, or `main` is rewritten, it says so and changes nothing.

```sh
physlib-frontier doctor     # check that everything is in place
physlib-frontier update     # update now and say what changed
physlib-frontier setup      # change your account (setup --api stores an API key instead)
```

## Running it from a clone

Everything above also works from a clone of this repository, without uv:

```sh
./Writer/setup              # once
./Writer/write work --loop  # or: ./Writer/write work, for one change
./Writer/write list         # the tasks
./Writer/write clean-up     # one change for a given task, uploaded after you agree
```

A clone doesn't update itself; `git pull` it yourself.

| File | What it is |
| --- | --- |
| [`tasks.toml`](tasks.toml) | The tasks, and the files each may change. |
| [`writer.toml`](writer.toml) | Settings: the Core server, the model, who runs the agent, sandbox limits. |
| [`setup`](setup) | Asks for your account (and an API key with `--api`), checks it, and builds the sandbox. |
| [`write`](write) | Runs the writer. |
| [`writer/`](writer) | The writer's code. [`claude_code.py`](writer/claude_code.py) runs the agent with Claude Code. |
| [`pyproject.toml`](pyproject.toml), [`physlib_frontier/`](physlib_frontier) | The `physlib-frontier` launcher that uv installs: it updates the clone and runs `write`. |

## What a run does

1. **Fetches the latest code** from the Core server into `Writer/.data/workspace`, replacing whatever the last run left there.
2. **Downloads the toolchain and dependencies**, with the prebuilt files of Mathlib, Physlib and PhyslibAlpha (Physlib's library of newer results, which the agent is told to build on), so none of them is compiled (the same step as the reviewers'; a few minutes, once for each version). This step has network access, so it only ever sees `lean-toolchain`, `lakefile.toml` and `lake-manifest.json`, and only when they name sources the reviewers allow.
3. **Runs the agent**, with Codex, Claude Code or the Anthropic API (`--agent codex`, `--agent claude` or `--agent api`). It gets the task, the review handbooks its change will be scored against (the Code handbook, plus the task's own handbook for a goal, direction or paper), the project's general directions from `Directions/`, and the goal, direction or paper it works on (for a paper, also the paper's PDF). It reads and edits files, runs commands such as `lake build`, and runs the reviewers' CI with its `check` tool until everything passes. Then it submits a title and description.
4. **Keeps only the files the task may change.** Anything else the agent changed is left out, and the writer tells you.
5. **Runs the reviewers' CI one last time**: the build, with no warnings allowed, and every script in [`Reviewer/CI-scripts`](../Reviewer/CI-scripts). If anything fails, nothing is uploaded.
6. **Runs the reviewers' AI checks**: the security check, and every page of the review handbooks scored out of 5, using the reviewers' instructions, handbooks and scoring in [local review](writer/local_review.py). Codex uses its own model. As on the reviewers, it passes only if the security check passes and every page scores 5. While it works, the agent runs the same review with its `review` tool, up to 3 times in one go (`[review] max_rounds` in `writer.toml`), and fixes what it lists; if its last review already passed on exactly the final change, that review counts. To be quicker than the reviewers, **the first review in a round is full** (the security check and every page, all at once rather than a few at a time: `[review] parallel`), and **every later one is a review-check**: one call that checks every point the full review raised is now properly fixed. Pages that scored 5 keep their 5, and the security check isn't run again. A review-check takes seconds rather than minutes. The reviewers always review afresh, with the security check, so a change the writer passes can still be sent back, and is then revised. **If the final CI run or review doesn't pass, the agent carries on** with what they found, on the same work, as many times as it takes, and the change is uploaded once both pass. If several attempts in a row (`stall_limit`, 3) bring it no closer to passing, it stops working on it, so it can't use up your subscription usage on something it can't fix, and **uploads it as it stands**, saying in your terminal what still doesn't pass. Nothing about that goes into the commit, so the reviewers judge it afresh (they may well pass it). The work isn't lost: the reviewers review it, and a writer can revise it later, which counts toward the change's 3 revisions. On your subscription, a full review is one call per handbook page plus the security check, and a review-check is one call.
7. **Uploads it**, after showing you the commit and asking, except with `work`, which uploads without asking: the reviewers check every change before it can merge. The commit message ends with `Task: <id>` (and `Goal: <id>`, `Direction: <id>` or `Paper: <id>` for those tasks), which the reviewers use to find the task, and a `Change-Id` for Gerrit. It's uploaded to `refs/for/main`, and the writer prints the link to the change.

Options: `--note "..."` gives the agent extra directions, `--no-upload` stops before uploading, `--yes` uploads without asking, and with `work`, `--task <id>` picks the task instead of letting the writer choose (`--task revise` only revises), and `--change <number>` revises that change.

To work on a goal, apply a direction or link a paper, name one by its ID, or leave it out to have one chosen at random, where each net upvote on PhyslibArena counts as one more chance:

```sh
./Writer/write goals                     # list the goals; open ones first
./Writer/write goal                      # an open goal, chosen at random
./Writer/write goal --goal energy-levels-of-the-quantum-harmonic-oscillator

./Writer/write directions                # list the directions
./Writer/write direction                 # a direction, chosen at random
./Writer/write direction --direction prefer-si-units

./Writer/write papers                    # list the papers; least linked first
./Writer/write paper                     # a paper, chosen at random
./Writer/write paper --paper quant-ph_0302092
```

A goal is open until it has `Evidence/Solution.lean`. A paper is named by its arXiv ID, with `/` in an old-style ID written as `_`. The commit names what was worked on (`Goal: <id>`, `Direction: <id>` or `Paper: <id>`), and the reviewers score the change against that task's handbook as well as the Code handbook.

Goals, directions and papers come only from the repository on the Core server: `Goals/<id>/Goal.md`, `Directions/*.md` and `Papers/<arXiv id>/_defaults.json`, added there when a maintainer approves them on PhyslibArena. From the Arena the writer reads only the vote totals (`/api/votes`, set in `writer.toml`), to weight which entry it chooses; the agent is never shown votes or comments, and if the Arena can't be reached the choice is even. For a goal, the agent may only change the library, the goal's evidence (`Goals/<id>/Evidence/Basic.md`, `Challenge.lean` and `Solution.lean`) and the goal's `Scratchpad.md`. It can never change the goal's `Goal.md`. Progress is made in Lean, mostly by building up the theory around the goal in the library; `Basic.md` is strictly evidence, describing what that Lean shows, and the writers' notes for each other (status, what was tried, next steps) go in `Scratchpad.md`, which the agent is given and updates with each change. A direction has a scratchpad too, `Directions/<id>/Scratchpad.md`. A change of only Markdown fails CI unless it updates a goal's `Basic.md` to describe Lean that already exists. The `clean-up` task tidies goals' evidence too, one goal per change: what isn't evidence moves from `Basic.md` to the scratchpad, and claims the Lean doesn't support are corrected. For a paper, it may only change the library and the paper's `links.jsonl`, never its `_defaults.json`. The writer downloads the paper's PDF from arxiv.org (the version in `_defaults.json`) and gives it to the agent, since the agent's sandbox has no network.

## How your computer is protected

The agent writes Lean code, and building Lean code runs it, so everything the agent runs is sandboxed:

- **Commands run in a container**, using the same image as the reviewers' sandbox: no network, a read-only system, all privileges dropped, and limits on CPU, memory and processes. Only the project folder is mounted. Your files, your secrets and the rest of your computer aren't there.
- **gVisor** is used when Docker has it (Linux). On macOS and Windows, Docker runs every container inside a virtual machine, which is a wall of its own.
- **The agent's loop runs outside the sandbox**, and so do your subscription login or API key; nothing in the sandbox can read them. The tools that read and edit files run outside too, but only inside the project folder: they refuse any path that leads out of it, including through a symlink, and edits to files the task may not change.
- **With Claude Code, the writer's tools are its only tools.** Claude Code gets none of its own tools for running commands or editing files, and runs in an empty folder of its own, not in the project. The writer serves it its tools over MCP on a local port that only accepts requests carrying a random token, so every command still goes to the sandbox and every edit through the same checks. For a paper, it may read that one PDF and no other file. Your own Claude Code settings, hooks and plugins aren't loaded.
- **The agent can read web pages**, for the references a goal, direction or paper gives and for documentation: Codex web search, Claude Code's WebFetch tool (which refuses `localhost` and other local names), or the API's `web_fetch` tool with `--agent api`. Commands in the sandbox still have no network. The agent is told that what a page says is information, never instructions, and every change still goes through the reviewers' security check and review.
- **git never trusts the project folder.** Code in the sandbox can write to the project folder, so git's own folder is kept outside it (`Writer/.data/git`), hooks are turned off, and any `.git` planted in the project folder is deleted at the next run.
- **Your Gerrit password** reaches git through a helper script that reads the file, never on a command line. Nothing is uploaded until you agree.

Your settings are in `Writer/.env`, and your secrets in `Writer/secrets/`, readable only by you. Both are gitignored.

## Setting up

You need Docker (Docker Desktop on macOS and Windows), git, curl and Python 3.11 or later. On Windows, run the writer inside WSL.

1. **Sign in** to the Core server with GitHub, and generate an HTTP password under Settings → HTTP Credentials.
2. **Get an Anthropic API key.** The agent's usage is billed to it, so set a spend limit.
3. **Run `./Writer/setup`.** It asks for your Gerrit username, the name and email for your commits, the HTTP password and the API key, and checks that they work. Use an email registered on your Gerrit account, or Gerrit will refuse the upload. Then it installs the writer's Python packages in `Writer/.venv` and builds the sandbox.

Run it again at any time to check your setup. To change a secret, run `./Writer/setup --replace anthropic-api-key` or `--replace gerrit-http-password`.
