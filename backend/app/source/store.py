"""Where the imported source code is kept: one folder for each pentest under the data directory,
and inside it the tree itself, in a folder called `ROOT_NAME` (see `paths.py`).

Importing unpacks into a new folder first and swaps it in only when the whole archive was
acceptable, so a refused import leaves what was there.
"""

import shutil
import uuid
from pathlib import Path

from app.config import get_settings
from app.source.archive import Unpacked, unpack
from app.source.paths import ROOT_NAME


def folder_for(pentest_id: uuid.UUID) -> Path:
    return get_settings().data_dir / "source" / str(pentest_id)


def tree_for(pentest_id: uuid.UUID) -> Path:
    return folder_for(pentest_id) / ROOT_NAME


def root_of(pentest_id: uuid.UUID) -> str | None:
    """The full path of the pentest's source code, or None when none is imported."""
    tree = tree_for(pentest_id)
    return str(tree) if tree.is_dir() else None


def import_archive(pentest_id: uuid.UUID, data: bytes) -> Unpacked:
    """Replace the pentest's source code with what `data` holds. Raises `ArchiveError` when the
    archive is not acceptable."""
    folder = folder_for(pentest_id)
    incoming = folder / f"incoming-{uuid.uuid4().hex}"
    incoming.mkdir(parents=True, exist_ok=True)
    # The tools run as another account: it may pass through to the tree, not list what is here.
    # Who gets as far as this folder is decided by the one above (docker/entrypoint.sh).
    folder.chmod(0o711)
    try:
        unpacked = unpack(data, incoming)
    except BaseException:  # whatever went wrong, nothing half unpacked is left behind
        shutil.rmtree(incoming, ignore_errors=True)
        raise
    shutil.rmtree(tree_for(pentest_id), ignore_errors=True)
    incoming.rename(tree_for(pentest_id))
    return unpacked


def remove_all(pentest_id: uuid.UUID) -> None:
    shutil.rmtree(folder_for(pentest_id), ignore_errors=True)
