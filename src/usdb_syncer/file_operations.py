"""File system operations."""

import shutil
from pathlib import Path

import send2trash

from usdb_syncer import errors, settings


def trash_or_delete_path(path: Path) -> None:
    if settings.get_trash_files():
        try:
            send2trash.send2trash(path)
        except send2trash.TrashPermissionError as err:
            raise errors.TrashError(path) from err
    else:
        shutil.rmtree(path) if path.is_dir() else path.unlink()
