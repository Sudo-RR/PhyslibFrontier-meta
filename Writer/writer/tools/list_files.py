"""The agent's `list_files` tool: list the project's files under a folder, excluding .lake."""

from __future__ import annotations

from collections import Counter

from anthropic import beta_tool

from workspace import PathError

# Past this many files, the subfolders are given with counts instead: every later model turn reads the answer again.
MOST_FILES = 100


def make(ctx):
    """The `list_files` tool, for the agent working in `ctx` (agent.Context)."""
    ws = ctx.workspace

    @beta_tool
    def list_files(folder: str = ".") -> str:
        """List the project's files under a folder, excluding .lake. A folder with many files gives its own
        files, and each subfolder with how many files are directly in it: list one of those to see them.

        Args:
            folder: The folder, relative to the project root.
        """
        try:
            root = ws.path(folder)
        except PathError as error:
            return f"Error: {error}"
        prefix = "" if root == ws.root.resolve() else ws.relative(root) + "/"
        files = ws.git("ls-files", "--cached", "--others", "--exclude-standard").splitlines()
        files = [f for f in files if f.startswith(prefix)]
        if len(files) > MOST_FILES:
            total = len(files)
            folders = Counter(f.rpartition("/")[0] for f in files if "/" in f.removeprefix(prefix))
            files = [f"{total} files. Here are the folder's own files, and its subfolders with how many files are "
                     "directly in each:",
                     *(f for f in files if "/" not in f.removeprefix(prefix)),
                     *(f"{name}/ ({count})" for name, count in sorted(folders.items()))]
        return "\n".join(files) or "No files."

    return list_files
