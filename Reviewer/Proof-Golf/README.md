# Proof golf

A task whose result CI alone can judge, meant for local models: replace one existing proof with one that is shorter **and** costs Lean less. No AI review is involved. For now a person picks the lemma and writes the replacement, and nothing here is connected to the reviewer or the writer.

`check <project> <patch>` accepts a patch only if all of these hold, and stops at the first that doesn't:

| Criterion | Holds when | Checked by |
| --- | --- | --- |
| Scope | One library file is modified, and it is the same, byte for byte, outside the proof of one `lemma` or `theorem` | `check`, [`golf.lean`](golf.lean) |
| Security | The existing security checks pass, before anything of the patch runs | `CI-scripts/05-static-security` |
| Statement | The lemma has the same name, universe parameters and elaborated type, and nothing else is declared | `golf.lean` |
| Length | The proof has strictly fewer tokens | `golf.lean` |
| Efficiency | Every one of 3 runs of the new proof uses strictly fewer heartbeats than every run of the old one | `golf.lean` |
| Correctness | The library builds with no warnings, every other CI script passes, and Lean's kernel accepts it again with only the three standard axioms | `reviewer.toml`'s `build_command`, the rest of [`CI-scripts`](../CI-scripts/README.md) |

**Tokens** are the atoms and identifiers of Lean's own syntax tree, from `:=` to the end of the proof. Whitespace, line breaks and comments don't count, and a long name counts the same as a short one.

**Heartbeats** are Lean's deterministic measure of work, counted for elaborating the whole lemma and checking it in the kernel, not for building the files that use it. Each run is a new process. Only the difference matters, since the number depends on the Lean version. The count is almost always the same from run to run, but a few proofs vary by a handful out of millions, which is why each version runs 3 times.

"No LLM" covers these criteria only: a proof can be shorter, cheaper and harder to read.

## Trying a proof

1. In a checkout of PhyslibFrontier at the commit in [`revision`](revision), replace one proof.
2. Save `git diff` as `candidates/<lemma>.patch`.
3. Push. [`proof-golf.yml`](../../.github/workflows/proof-golf.yml) checks every patch in `candidates/`, each in its own job.

On a computer with a built checkout: `Reviewer/Proof-Golf/check path/to/PhyslibFrontier my.patch`. It runs the patch's Lean code without a sandbox once the static security checks pass, so only do this with a patch you trust. In the workflow, each job is a throwaway machine with no secrets and a read-only token.

Use a disposable checkout: the checker restores tracked source with `git reset --hard HEAD`, but build artifacts and untracked files may remain. Do not run it concurrently with other work in the same checkout. This experimental checker is not a sandbox or an authorization mechanism for bypassing reviewer checks. Lean measurement subprocesses have a 600-second timeout; build and CI commands have a 1800-second timeout.

## Tests

- [`tests/test_proof_golf.py`](../tests/test_proof_golf.py): what the check accepts and rejects on a small project, the whole flow of `check`, and that a timeout stops Lean. Without Lean installed, the parts that need it are skipped.
- [`tests/test_physlib_golfs.py`](../tests/test_physlib_golfs.py): golfs merged into Physlib, each with its verdict and attempts to cheat with the same lemma. It needs the Lean dependencies, so only the workflow runs it. Some of these golfs are rejected on purpose: they were merged, but have more tokens or cost Lean more.
