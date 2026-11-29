"""Write a human-readable report of local GAP differences."""

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from usdb_syncer import db
from usdb_syncer.gui.song_table.gap_difference import local_txt_has_changes
from usdb_syncer.logger import song_logger
from usdb_syncer.song_txt import SongTxt
from usdb_syncer.usdb_song import UsdbSong


class _GapDifferenceRow(NamedTuple):
    song: UsdbSong
    text_path: Path | None
    local_gap: int | None
    usdb_gap: int | None
    difference: int | None
    status: str | None


def write_gap_difference_export(
    path: Path, songs: Iterable[UsdbSong]
) -> tuple[int, int]:
    """Write confirmed differences and pending/unavailable comparisons to a text file."""
    differences: list[_GapDifferenceRow] = []
    unresolved: list[_GapDifferenceRow] = []

    for song in songs:
        row = _make_row(song)
        if row is None:
            continue
        if row.difference is None:
            unresolved.append(row)
        else:
            differences.append(row)

    differences.sort(key=lambda row: (-abs(row.difference or 0), int(row.song.song_id)))
    unresolved.sort(key=lambda row: int(row.song.song_id))

    lines = [
        "USDB Syncer — GAP Difference Export",
        f"Generated: {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}",
        "Difference is local #GAP minus current USDB #GAP, in milliseconds.",
        "Confirmed non-zero differences are sorted by absolute difference, largest first.",
        "",
        f"Confirmed GAP differences ({len(differences)})",
        "=" * 32,
    ]
    if differences:
        for row in differences:
            lines.extend(_format_row(row))
    else:
        lines.append("No confirmed non-zero GAP differences.")

    lines.extend(
        ["", f"Pending or unavailable comparisons ({len(unresolved)})", "=" * 39]
    )
    if unresolved:
        for row in unresolved:
            lines.extend(_format_row(row))
    else:
        lines.append("None.")

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(differences), len(unresolved)


def _make_row(song: UsdbSong) -> _GapDifferenceRow | None:
    if not song.sync_meta or not local_txt_has_changes(song):
        return None

    text_path = song.sync_meta.txt_path()
    local_txt = (
        SongTxt.try_from_file(text_path, song_logger(song.song_id))
        if text_path and text_path.is_file()
        else None
    )
    local_gap = local_txt.headers.gap if local_txt else None
    if not local_txt:
        return _GapDifferenceRow(
            song,
            text_path,
            None,
            None,
            None,
            "Unavailable: local text missing or unreadable",
        )

    if not db.gap_difference_loaded(song.song_id):
        return _GapDifferenceRow(song, text_path, local_gap, None, None, "Pending")

    difference = db.get_gap_difference(song.song_id)
    if difference is None:
        return _GapDifferenceRow(
            song,
            text_path,
            local_gap,
            None,
            None,
            "Unavailable: USDB text could not be compared",
        )
    if difference == 0:
        return None
    return _GapDifferenceRow(
        song, text_path, local_gap, local_gap - difference, difference, None
    )


def _format_row(row: _GapDifferenceRow) -> list[str]:
    lines = [
        f"USDB ID: {row.song.song_id} — {row.song.artist} — {row.song.title}",
        f"Text file: {row.text_path or 'Missing'}",
        f"Local #GAP: {row.local_gap} ms"
        if row.local_gap is not None
        else "Local #GAP: unavailable",
    ]
    if row.usdb_gap is not None:
        lines.append(f"Current USDB #GAP: {row.usdb_gap} ms")
    if row.difference is not None:
        lines.append(f"Difference: {row.difference:+d} ms")
    if row.status:
        lines.append(f"Comparison: {row.status}")
    lines.append("")
    return lines
