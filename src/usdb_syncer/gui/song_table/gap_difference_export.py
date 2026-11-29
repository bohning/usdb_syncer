"""Write a human-readable report of local GAP and BPM differences."""

from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from usdb_syncer import db
from usdb_syncer.gui.song_table.gap_difference import local_txt_has_changes
from usdb_syncer.logger import song_logger
from usdb_syncer.song_txt import SongTxt
from usdb_syncer.usdb_song import UsdbSong


class _TimingDifferenceRow(NamedTuple):
    song: UsdbSong
    text_path: Path | None
    local_gap: int | None
    usdb_gap: int | None
    gap_difference: int | None
    local_bpm: float | None
    usdb_bpm: float | None
    bpm_difference: float | None
    status: str | None

    @property
    def has_difference(self) -> bool:
        return (self.gap_difference not in (None, 0)) or (
            self.bpm_difference not in (None, 0)
        )


def write_gap_difference_export(
    path: Path, songs: Iterable[UsdbSong]
) -> tuple[int, int]:
    """Write confirmed timing differences and pending/unavailable rows to a text file."""
    differences: list[_TimingDifferenceRow] = []
    unresolved: list[_TimingDifferenceRow] = []

    for song in songs:
        row = _make_row(song)
        if row is None:
            continue
        if row.has_difference:
            differences.append(row)
        else:
            unresolved.append(row)

    differences.sort(
        key=lambda row: (
            row.gap_difference in (None, 0),
            -abs(
                row.gap_difference
                if row.gap_difference not in (None, 0)
                else row.bpm_difference or 0
            ),
            int(row.song.song_id),
        )
    )
    unresolved.sort(key=lambda row: int(row.song.song_id))

    confirmed_heading = f"Confirmed GAP/BPM differences ({len(differences)})"
    lines = [
        "USDB Syncer — GAP and BPM Difference Export",
        f"Generated: {datetime.now().astimezone():%Y-%m-%d %H:%M:%S %Z}",
        "#GAP difference is local minus current USDB, in milliseconds.",
        "#BPM difference is local minus current USDB, in beats per minute.",
        "GAP differences are sorted by absolute difference, largest first. "
        "BPM-only differences follow, sorted by absolute BPM difference.",
        "",
        confirmed_heading,
        "=" * len(confirmed_heading),
    ]
    if differences:
        for row in differences:
            lines.extend(_format_row(row))
    else:
        lines.append("No confirmed non-zero GAP or BPM differences.")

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


def _make_row(song: UsdbSong) -> _TimingDifferenceRow | None:
    if not song.sync_meta or not local_txt_has_changes(song):
        return None

    text_path = song.sync_meta.txt_path()
    local_txt = (
        SongTxt.try_from_file(text_path, song_logger(song.song_id))
        if text_path and text_path.is_file()
        else None
    )
    local_gap = local_txt.headers.gap if local_txt else None
    local_bpm = local_txt.headers.bpm.value if local_txt else None
    if not local_txt:
        return _TimingDifferenceRow(
            song,
            text_path,
            None,
            None,
            None,
            None,
            None,
            None,
            "Unavailable: local text missing or unreadable",
        )

    if not db.gap_difference_loaded(song.song_id) or not db.bpm_difference_loaded(
        song.song_id
    ):
        return _TimingDifferenceRow(
            song, text_path, local_gap, None, None, local_bpm, None, None, "Pending"
        )

    gap_difference = db.get_gap_difference(song.song_id)
    bpm_difference = db.get_bpm_difference(song.song_id)
    unavailable = []
    if gap_difference is None:
        unavailable.append("GAP")
    if bpm_difference is None:
        unavailable.append("BPM")
    status = (
        f"Unavailable: USDB {' and '.join(unavailable)} text could not be compared"
        if unavailable
        else None
    )
    if gap_difference == 0 and bpm_difference == 0:
        return None
    if gap_difference is None and bpm_difference is None:
        return _TimingDifferenceRow(
            song, text_path, local_gap, None, None, local_bpm, None, None, status
        )
    return _TimingDifferenceRow(
        song,
        text_path,
        local_gap,
        local_gap - gap_difference if gap_difference is not None else None,
        gap_difference,
        local_bpm,
        local_bpm - bpm_difference if bpm_difference is not None else None,
        bpm_difference,
        status,
    )


def _format_row(row: _TimingDifferenceRow) -> list[str]:
    lines = [
        f"USDB ID: {row.song.song_id} — {row.song.artist} — {row.song.title}",
        f"Text file: {row.text_path or 'Missing'}",
    ]
    if row.gap_difference not in (None, 0) or row.status:
        lines.append(
            f"Local #GAP: {row.local_gap} ms"
            if row.local_gap is not None
            else "Local #GAP: unavailable"
        )
        if row.usdb_gap is not None:
            lines.append(f"Current USDB #GAP: {row.usdb_gap} ms")
        if row.gap_difference not in (None, 0):
            lines.append(f"Difference: {row.gap_difference:+d} ms")
    if row.bpm_difference not in (None, 0) or row.status:
        lines.append(
            f"Local #BPM: {row.local_bpm:g}"
            if row.local_bpm is not None
            else "Local #BPM: unavailable"
        )
        if row.usdb_bpm is not None:
            lines.append(f"Current USDB #BPM: {row.usdb_bpm:g}")
        if row.bpm_difference not in (None, 0):
            lines.append(f"Difference: {row.bpm_difference:+g}")
    if row.status:
        lines.append(f"Comparison: {row.status}")
    lines.append("")
    return lines
