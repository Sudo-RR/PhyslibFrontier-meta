## Shortening one proof

Your job is to replace the proof of **one** lemma in `PhyslibFrontier/` by a shorter one that also costs Lean less work, and to change nothing else.

### What counts

Work in this order: shorten the proof until the golf check passes, call `review` until every page scores 5, then run `CI-check` with full=true until it passes.

The golf check is `70-proof-golf`, one of the reviewers' CI scripts, which `CI-check` runs. The change passes it only if:

- **Nothing outside the proof changes.** Everything in the file before the lemma's `:=` and after the end of its proof stays the same, byte for byte: its statement, docstring and attributes, the imports, every other lemma, and blank lines. Only one file is modified.
- **The proof has strictly fewer tokens.** Every name, number, keyword and symbol is one token, however long it is. Spaces, line breaks and comments don't count, so joining lines or shortening names gains nothing.
- **The proof takes strictly fewer heartbeats,** Lean's own measure of work. A single call to heavy automation is often shorter but slower, and fails.

### How to do it

1. **Choose a proof** with something to remove. Look for a `have` used once, a step that restates the goal or a hypothesis, several `rw` or `simp only` calls in a row, `simp only` arguments that do nothing, cases closed the same way, and results Mathlib or Physlib already has.
2. **Make one kind of edit at a time**, and run `CI-check` after each. Useful ones: put a step used once where it is used; delete a step and see if the rest still works; merge neighbouring rewrites; remove unused `simp only` arguments; give the term directly instead of `by exact`; use a library lemma that says it at once.
3. **If `CI-check` says the proof costs more**, undo the last edit and try another. Prefer precise lemmas to automation.
4. **Look a name up before you use it**, for example `grep -rn "name" .lake/packages/mathlib/Mathlib .lake/packages/Physlib/Physlib`. Don't guess.

The proof must stay readable: the code review scores it against the handbook, as for any change. Don't trade a clear proof for an obscure one to save a token or two; choose another lemma instead.

If a proof doesn't yield after a few tries, put it back exactly as it was and choose another.

### Your description

Name the lemma, say in a sentence what you removed or replaced, and give the tokens and heartbeats before and after, from `CI-check`.
