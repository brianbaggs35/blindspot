"""Where a file is in the imported source code, as a path from its top folder.

The imported code is kept in a folder named `ROOT_NAME`, and tools are given the full path of
what to look at. What a tool prints about a file is that full path, a path from the folder it was
given, or a path with a leading slash. `relative_path` turns any of them into the one form the
rest of the app uses and refuses a path that could point outside the code.
"""

import re
from typing import Final

ROOT_NAME: Final = "blindspot-source"
MAX_PATH: Final = 500
_MARKER = f"/{ROOT_NAME}/"
_SEGMENTS = re.compile(r"/+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def relative_path(raw: object) -> str | None:
    """The path of a file inside the source code, or None when `raw` is not a path to one."""
    if not isinstance(raw, str) or _CONTROL.search(raw):
        return None
    text = raw.strip().replace("\\", "/")
    cut = f"/{text}".find(_MARKER)
    if cut >= 0:
        text = f"/{text}"[cut + len(_MARKER) :]
    parts = [part for part in _SEGMENTS.split(text) if part and part != "."]
    if not parts or ".." in parts:
        return None
    path = "/".join(parts)
    return path if len(path) <= MAX_PATH else None
