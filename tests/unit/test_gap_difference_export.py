"""Tests for exporting local GAP differences as a text report."""

import os
from copy import copy
from pathlib import Path

from usdb_syncer import SongId, db
from usdb_syncer.db import JobStatus
from usdb_syncer.gui.song_table.gap_difference_export import write_gap_difference_export
from usdb_syncer.sync_meta import Resource, ResourceFile
from usdb_syncer.usdb_song import UsdbSong


def _changed_song(
    song: UsdbSong,
    resource_dir: Path,
    tmp_path: Path,
    song_id: int,
    local_gap: int,
    local_bpm: float = 250,
) -> UsdbSong:
    changed_song = copy(song)
    changed_song.song_id = SongId(song_id)
    assert changed_song.sync_meta
    changed_song.sync_meta = copy(changed_song.sync_meta)
    song_dir = tmp_path / str(song_id)
    song_dir.mkdir()
    changed_song.sync_meta.path = song_dir / ".usdb"
    text_path = song_dir / "song.txt"
    text = Path(resource_dir, "txt", "normalized", "regular.txt")
    local_text = (
        text.read_text(encoding="utf-8")
        .replace("#GAP:12345", f"#GAP:{local_gap}")
        .replace("#BPM:250", f"#BPM:{local_bpm:g}")
    )
    text_path.write_text(local_text, encoding="utf-8")
    expected_mtime_ns = text_path.stat().st_mtime_ns
    os.utime(text_path, ns=(expected_mtime_ns, expected_mtime_ns + 5_000_000_000))
    changed_song.sync_meta.txt = Resource(
        JobStatus.SUCCESS,
        ResourceFile("song.txt", expected_mtime_ns // 1_000, "db-text"),
    )
    return changed_song


def test_export_sorts_differences_and_lists_pending_or_unavailable(
    song: UsdbSong, resource_dir: Path, tmp_path: Path
) -> None:
    db.clear_text_differences()
    larger = _changed_song(song, resource_dir, tmp_path, 62001, 12000)
    smaller = _changed_song(song, resource_dir, tmp_path, 62002, 12345)
    unchanged = _changed_song(song, resource_dir, tmp_path, 62003, 12345)
    pending = _changed_song(song, resource_dir, tmp_path, 62004, 12500)
    unavailable = _changed_song(song, resource_dir, tmp_path, 62005, 13000)
    bpm_only = _changed_song(song, resource_dir, tmp_path, 62009, 12345, 200)
    smaller_bpm_only = _changed_song(song, resource_dir, tmp_path, 62010, 12345, 211)
    db.set_gap_difference(larger.song_id, -120)
    db.set_bpm_difference(larger.song_id, 2.5)
    db.set_gap_difference(smaller.song_id, 35)
    db.set_bpm_difference(smaller.song_id, 0)
    db.set_gap_difference(unchanged.song_id, 0)
    db.set_bpm_difference(unchanged.song_id, 0)
    db.set_gap_difference(unavailable.song_id, None)
    db.set_bpm_difference(unavailable.song_id, None)
    db.set_gap_difference(bpm_only.song_id, 0)
    db.set_bpm_difference(bpm_only.song_id, -10)
    db.set_gap_difference(smaller_bpm_only.song_id, 0)
    db.set_bpm_difference(smaller_bpm_only.song_id, 1)
    output_path = tmp_path / "gap-differences.txt"

    difference_count, unresolved_count = write_gap_difference_export(
        output_path,
        [larger, smaller, unchanged, pending, unavailable, smaller_bpm_only, bpm_only],
    )

    report = output_path.read_text(encoding="utf-8")
    assert difference_count == 4
    assert unresolved_count == 2
    assert report.index("USDB ID: 62001") < report.index("USDB ID: 62002")
    assert report.index("USDB ID: 62002") < report.index("USDB ID: 62009")
    assert report.index("USDB ID: 62009") < report.index("USDB ID: 62010")
    assert f"USDB ID: 62001 — {larger.artist} — {larger.title}" in report
    assert f"Text file: {larger.sync_meta.txt_path()}" in report
    assert "Local #GAP: 12000 ms" in report
    assert "Current USDB #GAP: 12120 ms" in report
    assert "Difference: -120 ms" in report
    assert "Difference: +35 ms" in report
    assert "Local #BPM: 250" in report
    assert "Current USDB #BPM: 247.5" in report
    assert "Difference: +2.5" in report
    assert "Local #BPM: 200" in report
    assert "Current USDB #BPM: 210" in report
    assert "Difference: -10" in report
    bpm_only_entry = report.split("USDB ID: 62009", maxsplit=1)[1].split(
        "\n\n", maxsplit=1
    )[0]
    assert "Local #GAP:" not in bpm_only_entry
    assert "USDB ID: 62003" not in report
    assert "USDB ID: 62004" in report and "Comparison: Pending" in report
    assert "USDB ID: 62005" in report
    assert "USDB GAP and BPM text could not be compared" in report


def test_export_omits_songs_without_local_text_changes_and_handles_empty_report(
    song: UsdbSong, resource_dir: Path, tmp_path: Path
) -> None:
    db.clear_text_differences()
    unchanged = _changed_song(song, resource_dir, tmp_path, 62006, 12345)
    assert (
        unchanged.sync_meta and unchanged.sync_meta.txt and unchanged.sync_meta.txt.file
    )
    text_path = unchanged.sync_meta.txt_path()
    assert text_path
    unchanged.sync_meta.txt.file._is_in_sync = None
    recorded_mtime_ns = unchanged.sync_meta.txt.file.mtime * 1_000
    os.utime(text_path, ns=(recorded_mtime_ns, recorded_mtime_ns))

    without_sync_metadata = copy(unchanged)
    without_sync_metadata.song_id = SongId(62007)
    without_sync_metadata.sync_meta = None
    output_path = tmp_path / "empty-gap-differences.txt"

    difference_count, unresolved_count = write_gap_difference_export(
        output_path, [unchanged, without_sync_metadata]
    )

    report = output_path.read_text(encoding="utf-8")
    assert (difference_count, unresolved_count) == (0, 0)
    assert "No confirmed non-zero GAP or BPM differences." in report
    assert "Pending or unavailable comparisons (0)" in report
    assert "None." in report
    assert "USDB ID: 62006" not in report
    assert "USDB ID: 62007" not in report


def test_export_lists_missing_local_text_as_unavailable(
    song: UsdbSong, resource_dir: Path, tmp_path: Path
) -> None:
    db.clear_text_differences()
    missing_text = _changed_song(song, resource_dir, tmp_path, 62008, 12345)
    assert missing_text.sync_meta
    text_path = missing_text.sync_meta.txt_path()
    assert text_path
    text_path.unlink()
    db.set_gap_difference(missing_text.song_id, 25)
    output_path = tmp_path / "missing-gap-text.txt"

    difference_count, unresolved_count = write_gap_difference_export(
        output_path, [missing_text]
    )

    report = output_path.read_text(encoding="utf-8")
    assert (difference_count, unresolved_count) == (0, 1)
    assert "USDB ID: 62008" in report
    assert f"Text file: {text_path}" in report
    assert "Local #GAP: unavailable" in report
    assert "Unavailable: local text missing or unreadable" in report
