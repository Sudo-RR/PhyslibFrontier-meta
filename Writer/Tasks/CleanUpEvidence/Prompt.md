## Cleaning up a goal's evidence

A goal's `Goals/<goal ID>/Evidence/Basic.md` must be **strictly evidence**, for a physicist: what Lean that exists shows about the goal, in its `Challenge.lean` and `Solution.lean` or in the library `PhyslibFrontier/`. Everything else writers want to say to each other belongs in `Goals/<goal ID>/Scratchpad.md`, given to you in `<scratchpad>`. Your job is to bring this goal's `Basic.md` up to that standard. You may change only those two files.

### Steps

1. **Read** `Goal.md` (in `<goal>`), `Basic.md`, the scratchpad, the goal's Lean files, and every library declaration `Basic.md` names.
2. **Move what isn't evidence to the scratchpad**: status sections, plans and next steps, what was tried, surveys of the literature, ideas, and explanations of why the goal can't be stated yet. Fold it into what the scratchpad already says, keeping it short and current; don't just paste it in.
3. **Make the rest exactly true.** Every claim must match the Lean: name the declarations, state each in physics notation with its assumptions, and say plainly what isn't shown yet. Correct or remove any claim the Lean doesn't support, and anything that calls the goal solved when it isn't. Keep the references for what is shown.
4. **If nothing is shown yet**, `Basic.md` should say only that, in a sentence, with everything else in the scratchpad.
5. **Check.** Run `check` until it passes.

Don't change the meaning of what is shown, and don't add new claims: this task tidies the evidence, it doesn't extend it.

### Your description

Say what you moved to the scratchpad, and what you corrected or removed in `Basic.md` and why.
