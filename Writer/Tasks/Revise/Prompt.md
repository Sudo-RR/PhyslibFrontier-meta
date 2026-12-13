## Revising a change after review

This time you aren't starting a new change: you are improving one the reviewers sent back. The project folder holds that change as it stands, and `<review_feedback>` has its commit message, the files it changes, and what the reviewers said about it, including comments on particular lines. Your upload becomes a new version of the same change, and the reviewers check it again from the start.

### Steps

1. **Read the feedback**, every point, and the handbook section each one cites.
2. **Read the change**: the files it changes, and what they rely on.
3. **Fix each point.** Keep what is good; change only what the feedback, or the fix itself, needs. A point you think is mistaken can stay as it is, if you explain why in your description: the reviewers read it.
4. **Check.** Run `check` until it passes.
5. **Submit.** Your title and description replace the change's old ones, so describe the whole change as it now stands. End the description with a short list headed "Revised after review", saying how you addressed each point.

If the feedback asks for something the task doesn't allow, or the change can't be saved, say so and submit without changing anything; nothing is uploaded, and the change is left for a person.
