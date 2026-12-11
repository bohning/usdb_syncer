"""Helpers for comparing local text file GAP values with USDB."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from usdb_syncer.usdb_song import UsdbSong


def local_txt_has_changes(song: UsdbSong) -> bool:
    """Use the resource timestamp check to determine whether local text changed."""
    if not (sync_meta := song.sync_meta) or not (txt := sync_meta.txt) or not txt.file:
        return False
    return not txt.file.is_in_sync(sync_meta.path.parent)
