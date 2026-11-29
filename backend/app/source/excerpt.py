"""A few lines of the imported source code, read back to show where a finding is.

Only lines of a plain text file inside the pentest's own tree are read, never a link, and the
path is checked again here, not trusted because it came from a result. What is returned has
anything that looks like a secret hidden, because a finding that is about a leaked key should not
show the key to everyone who can open the page.
"""

import re
import uuid
from dataclasses import dataclass
from typing import Final

from app.redact import redact
from app.source.paths import relative_path
from app.source.store import tree_for

MAX_FILE_BYTES: Final = 2 * 1024 * 1024
MAX_LINE_CHARS: Final = 300
MAX_CONTEXT: Final = 10
# A long run of letters and digits (a key, a token, a hash) is hidden even when nothing names it.
_TOKEN = re.compile(r"\b(?=[A-Za-z0-9+/_=-]*\d)(?=[A-Za-z0-9+/_=-]*[A-Za-z])[A-Za-z0-9+/_=-]{32,}")
HIDDEN: Final = "[hidden]"


class ExcerptError(ValueError):
    """The lines cannot be shown. The message is safe to show."""


@dataclass(frozen=True)
class Excerpt:
    path: str
    start: int
    lines: list[str]
    hidden: bool


def hide_secrets(text: str) -> str:
    """The text with anything that looks like a secret or a long token replaced."""
    return _TOKEN.sub(HIDDEN, redact(text))


def read_excerpt(pentest_id: uuid.UUID, path: str, line: int, context: int = 3) -> Excerpt:
    """The `context` lines either side of `line`, and the line itself, of a file of the code."""
    clean = relative_path(path)
    if clean is None or clean != path:
        raise ExcerptError("That is not a path inside the source code")
    tree = tree_for(pentest_id).resolve()
    target = tree.joinpath(*clean.split("/"))
    if tree not in target.resolve().parents or target.is_symlink() or not target.is_file():
        raise ExcerptError("There is no such file in the source code")
    if target.stat().st_size > MAX_FILE_BYTES:
        raise ExcerptError("That file is too large to show")
    data = target.read_bytes()
    if b"\0" in data[:8192]:
        raise ExcerptError("That file is not text")
    rows = data.decode("utf-8", errors="replace").splitlines()
    if not 1 <= line <= max(len(rows), 1):
        raise ExcerptError("That line is not in the file")
    around = max(0, min(context, MAX_CONTEXT))
    first = max(1, line - around)
    chosen = [row[:MAX_LINE_CHARS] for row in rows[first - 1 : line + around]]
    shown = [hide_secrets(row) for row in chosen]
    return Excerpt(clean, first, shown, shown != chosen)
