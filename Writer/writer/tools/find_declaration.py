"""The agent's `find_declaration` tool: search the declarations of Mathlib, Physlib and PhyslibFrontier."""

from __future__ import annotations

from anthropic import beta_tool

from tools.common import clipper


def make(ctx):
    """The `find_declaration` tool, for the agent working in `ctx` (agent.Context)."""
    clip = clipper(ctx)

    @beta_tool
    def find_declaration(query: str) -> str:
        """Search the declarations of Mathlib, Physlib and PhyslibFrontier by meaning, name or type: the ten best,
        each with its full name, its statement and its file:line. The module to import is the file's path from the
        library's name on, with dots. A lemma "made by `to_additive`" is shown with the multiplicative statement
        it comes from. The first search after the dependencies change takes about a minute.

        Args:
            query: One of these. If it misses, try another of them rather than other words for the same:
                the statement as Lean writes it, such as `‖a • x‖ ≤ ‖a‖ * ‖x‖` (best for Mathlib, where many
                lemmas have no docstring); a name in Mathlib's style, such as `norm_smul_le`; or a few words, such
                as `norm of a scalar multiple`.
        """
        result = ctx.sandbox.find_declaration(query)
        return clip(result.output.strip() if result.passed else f"Error: {result.output}")

    return find_declaration
