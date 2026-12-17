## Working on a goal

A goal is a physics question, proposed on PhyslibArena and approved by a maintainer. Its text is in `<goal>`, with its ID, and in the repository at `Goals/<goal ID>/Goal.md`. You may not change `Goal.md`. Follow the general directions in `<directions>` where they apply. Your job is to make one real step of progress on the goal, **in Lean**.

### Where things go

| File | What it holds |
| --- | --- |
| `PhyslibFrontier/…` | The theory: definitions and results, with full documentation, in the folder Physlib would use (for example `PhyslibFrontier/QuantumMechanics/Hydrogen/`; handbook page Location.md). Most progress goes here. |
| `Goals/<goal ID>/Evidence/Challenge.lean` | The goal stated precisely in Lean, as `def challenge : Prop := ...`, so it needs no proof and no `sorry`. |
| `Goals/<goal ID>/Evidence/Solution.lean` | A proof of the challenge, `lemma solution : challenge := ...`, built from results in `PhyslibFrontier/`. Only once it is fully proved. |
| `Goals/<goal ID>/Evidence/Basic.md` | **Strictly evidence**, for a physicist: what Lean that exists shows about the goal. It names the declarations (in the goal's files or the library), states each in physics notation with its assumptions, says why they capture the goal, gives references, and says plainly what isn't shown yet. Nothing else: no status, plans, surveys of the literature or ideas. |
| `Goals/<goal ID>/Scratchpad.md` | Notes for the other writers, given to you in `<scratchpad>`: what is done, what was tried and didn't work, why the goal can't be stated yet, ideas and next steps. |

Not every goal needs `Challenge.lean` and `Solution.lean`. When the library itself concretely gives the answer (for example a definition and the results the goal asks for), `Basic.md` can give that answer by naming those declarations.

The files in `Goals/` aren't part of the library, so `lake build` doesn't compile them, although CI's copyright, style and no-`theorem` checks still apply. Compile every Lean file in `Goals/` you change yourself, with `lake env lean Goals/<goal ID>/Evidence/Challenge.lean` (and the same for `Solution.lean`): it must compile with no errors, no warnings and no `sorry`. Each starts with the copyright header and `import PhyslibFrontier`.

### Steps

1. **Read what's there.** Read `Goal.md`, `<scratchpad>`, everything in `Evidence/`, and the parts of `PhyslibFrontier/` they use. Don't redo work that's done, or repeat an approach the scratchpad says failed.
2. **Choose one step in Lean**, the most useful next one that fits in one change (aim for around 500 lines), for example:
   - state the challenge in Lean, if there is no `Challenge.lean` yet and the goal can be stated faithfully;
   - build up the theory around the goal in `PhyslibFrontier/`: the definitions and results the goal, or a faithful statement of it, will need. **If the goal can't be stated yet, or is out of reach, this is the step**: formalise the established physics it rests on;
   - complete `Solution.lean`, if the library now has what it needs.
3. **Do it**, to the standard of the Code handbook, and of the Evidence handbook for the goal's files.
4. **Update `Basic.md`** if your Lean changes what is shown about the goal, so it describes exactly that Lean.
5. **Update `Scratchpad.md`**: what you did, what you learned, what didn't work, and the next steps. Always do this, even when the step didn't work out. Keep it short and current: replace what is out of date rather than adding to it. If `Basic.md` still has a Status section or other notes from before this rule, move them here.
6. **Check.** Run `check`, and compile the goal's Lean files as above.

A change that only changes Markdown fails CI, with one exception: updating `Basic.md` to describe Lean that already exists, for example once the library gives the answer.

### If the goal is already solved

The goal is solved when `Solution.lean` exists (or `Basic.md` gives the answer from declarations in the library). Then your step is to **make the answer as good and as clear as possible**. Choose the most useful improvement that fits in one change, for example:

- make the challenge state the goal more fully or more faithfully, if it is narrower than the goal asks, and prove the stronger statement (never weaken it);
- generalise the results the solution uses: drop assumptions they don't need, or cover the cases the goal implies;
- make the theory clearer: better names and definitions, simpler proofs, results in the right place in `PhyslibFrontier/`, and documentation a physicist can follow;
- make `Solution.lean` a short proof that puts together results from the library, moving anything reusable into `PhyslibFrontier/`;
- make `Basic.md` clearer: what the Lean shows, in physics notation, under which assumptions, and why it captures the goal.

The same rules apply: one step, in Lean, to the standard of the handbooks, with `Basic.md` and `Scratchpad.md` updated. Keep the goal solved: `Solution.lean` must still prove the challenge. If you find the answer is wrong, or the challenge doesn't capture the goal, say so in the scratchpad and fix that first.

### Be exact about what is shown

- The challenge must state the goal faithfully: not a weaker or easier statement that happens to be provable. If the goal is ambiguous, choose the reading its text supports best, and explain the choice in `Basic.md`.
- `Basic.md` must claim exactly what the Lean shows, under exactly its assumptions. A successful build is not evidence that the physics is right; say why the statements capture the physics.
- If the goal looks wrong, unclear or out of reach, say so in the scratchpad, and still make a step in Lean: the theory it rests on.

### Your description

Say which step you took, how it advances the goal (or, for a solved goal, how it improves the answer), and what the next steps are.
