# PhyslibArena

PhyslibArena is where people suggest what PhyslibFrontier should work on. It does three things:

1. **Submit.** Anyone signed in with GitHub can submit a **question** (a physics result to establish), a **direction** (general guidance for all the work), or a **paper** (by its arXiv ID; the Arena looks up its title, authors and abstract on arXiv).
2. **Holding area.** Submissions wait there until a maintainer approves or rejects them.
3. **Add to the repository.** Approving opens a change on the Core server, from the Arena's own Gerrit account:
   - a question becomes `Goals/<id>/Goal.md`,
   - a direction becomes `Directions/<id>.md`,
   - a paper becomes `Papers/<arXiv id>/_defaults.json` (an old-style ID's `/` written as `_`).

   The reviewer servers check the change and merge it, and the Arena then lists it.

The **Review process** page shows exactly how changes are reviewed: the steps, every page of the review handbooks (readable on the page, with links to suggest an edit on GitHub), the 1–5 scoring, the CI checks and the reviewers' instructions. It reads them from this repository's `Reviewer/` folder, so it always matches what the reviewers use.

The **Activity** page shows everything happening over the last 30 days, colour-coded by stage: submissions in the holding area, changes waiting for review, sent back, approved, merged or abandoned, with each change's votes and a feed of events. It refreshes every minute. The **Goals** page lists questions, directions and papers together, with a chip to show only one kind. Signed-in people can vote an entry up or down and comment on it; the score orders the list. Votes and comments are kept on the Arena only, so writers and reviewers never read them. The header has three links: Goals, Activity and About. Proposing, your submissions and the maintainers' holding area are reached from the Goals page; About explains how to contribute and links to running a writer, the Core server and the GitHub mirror.

The landing page (the address with nothing after it, and the wordmark) introduces the Arena and shows how to run a writer on your own Claude subscription, in two lines (see [`Writer/README.md`](../Writer/README.md)), and the header links to the repository on the Core server and to its read-only copy on GitHub.

The writer and reviewer agents never talk to the Arena. They read `Goals/` and `Directions/` from the repository, so what the Arena shows is exactly what they work from. Writers add their evidence for a goal in `Goals/<id>/Evidence/`, which the Arena shows on the goal's page:

| File | Holds |
| --- | --- |
| `Basic.md` | The evidence for a physicist, and the work's status |
| `Challenge.lean` | The question stated in Lean |
| `Solution.lean` | Its proof |

## Papers

Each paper's folder links its results to the library in the [Literature Links](https://github.com/mathlib-initiative/literature-links/blob/main/docs/spec.md) format:

| File | Holds |
| --- | --- |
| `Papers/<arXiv id>/_defaults.json` | Added by the Arena: the paper (its citation and arXiv ID) as the subject template, and this repository as the Lean object template, shared by every link |
| `Papers/<arXiv id>/links.jsonl` | One annotation per line: a passage of the paper (`title`, `location.page`, `transcription`), the Lean declarations (`location.declaration`, `module`), the `relation` (`exactMatch`, `closeMatch`, `broadMatch`, `narrowMatch`, `hasPart`, `relatedMatch`, `noMatch`), and optionally `status`, `kind` and `note` |

Other `.json` files in the folder are read as one annotation each, as the format allows. The Arena's paper page shows each result next to the declarations that state it, with the relation, and links each declaration to its source on the Core server (or on GitHub, for another library at a given version). Links are added through the `paper` task with a `Paper: <arXiv id>` line; the reviewers check the file's shape, and the code review scores each change against the [Paper handbook](../Reviewer/Code-Review/Paper-Handbook/Paper.md).

| Folder | What it is | Edit it to |
| --- | --- | --- |
| [`public/`](public) | The website: one page, styles and script. See the [design guide](DESIGN.md). | change how the Arena looks |
| [`backend/`](backend) | The web server, the holding area, sign-in, and the link to the Core. See [`backend/README.md`](backend/README.md). | change what the Arena does |
| [`server/`](server) | Runs the Arena on a server and keeps it updated. See [`server/README.md`](server/README.md). | change how it is installed |

## Run it on your own machine

With Python 3.10 or later, from the `Arena/` folder:

```sh
python3 backend/server.py --dev-login <your-github-login> --maintainers <your-github-login> \
  --core-url http://localhost:8090/
```

Open http://127.0.0.1:8876/.
- **`--dev-login`** signs you in as that GitHub user without GitHub. It only works on your own machine.
- **`--core-url`** points at a local Core trial (`./Core/initial-setup --local`). Approving also needs the Arena's Gerrit account: add `--gerrit-user physlib-arena --gerrit-password-file <file>`, using the password printed by `./Core/initial-setup --local --create-account physlib-arena`.

Local data goes in `backend/.local/`, which git ignores.

## Attribution

The header, footer and theme are adapted from the Physlib website. See [`vendor-navbar/UPSTREAM.md`](vendor-navbar/UPSTREAM.md) and the [Physlib website license](LICENSE.physlib-website). Fonts: [Geist, under the OFL](public/fonts/OFL.txt). Maths in goals, directions, papers and submissions (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`) is typeset with [KaTeX](https://katex.org) 0.16.11, [under the MIT license](public/vendor/katex/LICENSE): `katex.min.js`, `contrib/auto-render.min.js`, `katex.min.css` and the `woff2` fonts, copied unchanged from the npm package (integrity `sha512-RQrI8rlHY92OLf3rho/Ts8i/XvjgguEjOkO1BEXcU3N8BqPpSzBNwV/G0Ukr+P/l3ivvJUE/Fa/CwbS6HesGNQ==`). It is served from the Arena itself, so the page still loads no scripts from elsewhere.
