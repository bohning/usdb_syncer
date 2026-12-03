"""Tests for comparing local text GAP values with USDB."""

import os
from copy import copy
from pathlib import Path
from threading import Event
from unittest.mock import Mock, call

import pytest
import requests

from usdb_syncer import SongId, db
from usdb_syncer.db import JobStatus
from usdb_syncer.gui.song_table import gap_difference_loader
from usdb_syncer.gui.song_table.column import Column
from usdb_syncer.gui.song_table.gap_difference import local_txt_has_changes
from usdb_syncer.gui.song_table.gap_difference_loader import (
    TextDifferences,
    TextDifferencesLoader,
    calculate_text_differences,
)
from usdb_syncer.gui.song_table.table_model import _tooltip_data
from usdb_syncer.sync_meta import Resource, ResourceFile
from usdb_syncer.usdb_song import UsdbSong


def _set_text_resource(song: UsdbSong, tmp_path: Path, in_sync: bool) -> None:
    assert song.sync_meta
    song.sync_meta.path = tmp_path / ".usdb"
    text_path = tmp_path / "song.txt"
    text_path.write_text("local song text", encoding="utf-8")
    expected_mtime_ns = text_path.stat().st_mtime_ns
    if not in_sync:
        os.utime(text_path, ns=(expected_mtime_ns, expected_mtime_ns + 5_000_000_000))
    song.sync_meta.txt = Resource(
        JobStatus.SUCCESS,
        ResourceFile("song.txt", expected_mtime_ns // 1_000, "db-text"),
    )


@pytest.mark.parametrize(("in_sync", "expected"), [(True, False), (False, True)])
def test_local_txt_has_changes_uses_resource_sync_state(
    song: UsdbSong, tmp_path: Path, in_sync: bool, expected: bool
) -> None:
    _set_text_resource(song, tmp_path, in_sync)

    assert local_txt_has_changes(song) is expected


@pytest.mark.parametrize(
    (
        "local_gap",
        "remote_gap",
        "local_bpm",
        "remote_bpm",
        "expected_gap",
        "expected_bpm",
    ),
    [(12345, 12300, 250.5, 250, 45, 0.5), (12200, 12300, 249.75, 250, -100, -0.25)],
)
def test_calculate_text_differences_is_local_minus_usdb_and_fetches_once(
    monkeypatch: pytest.MonkeyPatch,
    resource_dir: Path,
    tmp_path: Path,
    local_gap: int,
    remote_gap: int,
    local_bpm: float,
    remote_bpm: float,
    expected_gap: int,
    expected_bpm: float,
) -> None:
    txt_path = Path(resource_dir, "txt", "normalized", "regular.txt")
    local_text = txt_path.read_text(encoding="utf-8").replace(
        "#GAP:12345", f"#GAP:{local_gap}"
    )
    local_text = local_text.replace("#BPM:250", f"#BPM:{local_bpm}")
    remote_text = local_text.replace(f"#GAP:{local_gap}", f"#GAP:{remote_gap}")
    remote_text = remote_text.replace(f"#BPM:{local_bpm}", f"#BPM:{remote_bpm}")
    local_path = tmp_path / "song.txt"
    local_path.write_text(local_text, encoding="utf-8")
    get_notes = Mock(return_value=remote_text)
    monkeypatch.setattr(gap_difference_loader, "get_notes", get_notes)

    assert calculate_text_differences(SongId(123), local_path) == TextDifferences(
        expected_gap, expected_bpm
    )
    get_notes.assert_called_once()
    assert get_notes.call_args.kwargs == {"timeout": 3, "retry_timeout": True}


def test_calculate_text_differences_returns_none_for_unparseable_usdb_text(
    monkeypatch: pytest.MonkeyPatch, resource_dir: Path, tmp_path: Path
) -> None:
    txt_path = Path(resource_dir, "txt", "normalized", "regular.txt")
    local_path = tmp_path / "song.txt"
    local_path.write_text(txt_path.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(
        gap_difference_loader, "get_notes", lambda *_, **__: "not a song"
    )

    assert calculate_text_differences(SongId(123), local_path) == TextDifferences(
        None, None
    )


def test_calculate_text_differences_skips_usdb_fetch_for_unparseable_local_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    local_path = tmp_path / "song.txt"
    local_path.write_text("not a song", encoding="utf-8")
    monkeypatch.setattr(
        gap_difference_loader,
        "get_notes",
        lambda *_: pytest.fail("should not fetch USDB for invalid local text"),
    )

    assert calculate_text_differences(SongId(123), local_path) == TextDifferences(
        None, None
    )


def test_cancelled_text_differences_loader_skips_pending_songs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        gap_difference_loader,
        "calculate_text_differences",
        lambda *_: pytest.fail("cancelled loader must not fetch song text"),
    )
    signals = Mock()
    cancel_event = Event()
    cancel_event.set()
    loader = TextDifferencesLoader(
        2, [(SongId(123), tmp_path / "song.txt")], signals, cancel_event
    )

    loader.run()

    signals.loaded.emit.assert_not_called()
    signals.finished.emit.assert_called_once_with(2)


def test_text_differences_loader_stops_after_network_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calculate = Mock(side_effect=requests.ConnectionError("offline"))
    monkeypatch.setattr(gap_difference_loader, "calculate_text_differences", calculate)
    signals = Mock()
    loader = TextDifferencesLoader(
        3,
        [(SongId(123), tmp_path / "first.txt"), (SongId(124), tmp_path / "second.txt")],
        signals,
        Event(),
    )

    loader.run()

    calculate.assert_called_once()
    assert signals.loaded.emit.call_args_list == [
        call(3, 123, TextDifferences(None, None)),
        call(3, 124, TextDifferences(None, None)),
    ]
    signals.finished.emit.assert_called_once_with(3)


@pytest.mark.parametrize("difference", [84, -51])
def test_gap_difference_column_displays_signed_milliseconds(
    song: UsdbSong, tmp_path: Path, difference: int
) -> None:
    song.song_id = SongId(60001 + abs(difference))
    _set_text_resource(song, tmp_path, in_sync=False)
    db.set_gap_difference(song.song_id, difference)

    assert Column.GAP_DIFFERENCE.cell_display_data(song) == f"{difference:+d} ms"


def test_gap_difference_column_hides_in_sync_text(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60003)
    _set_text_resource(song, tmp_path, in_sync=True)
    db.set_gap_difference(song.song_id, 42)

    assert Column.GAP_DIFFERENCE.cell_display_data(song) == ""


def test_gap_difference_column_shows_pending_marker(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60004)
    _set_text_resource(song, tmp_path, in_sync=False)

    assert Column.GAP_DIFFERENCE.cell_display_data(song) == "…"


def test_gap_difference_column_hides_zero_or_unavailable_values(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60005)
    _set_text_resource(song, tmp_path, in_sync=False)

    db.set_gap_difference(song.song_id, 0)
    assert Column.GAP_DIFFERENCE.cell_display_data(song) == ""

    db.set_gap_difference(song.song_id, None)
    assert Column.GAP_DIFFERENCE.cell_display_data(song) == ""


@pytest.mark.parametrize(
    ("difference", "expected"), [(1.5, "+1.5 BPM"), (-0.25, "-0.25 BPM")]
)
def test_bpm_difference_column_displays_signed_values(
    song: UsdbSong, tmp_path: Path, difference: float, expected: str
) -> None:
    song.song_id = SongId(60100 + int(abs(difference) * 100))
    _set_text_resource(song, tmp_path, in_sync=False)
    db.set_bpm_difference(song.song_id, difference)

    assert Column.BPM_DIFFERENCE.cell_display_data(song) == expected


def test_bpm_difference_column_hides_in_sync_text(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60150)
    _set_text_resource(song, tmp_path, in_sync=True)
    db.set_bpm_difference(song.song_id, 1.5)

    assert Column.BPM_DIFFERENCE.cell_display_data(song) == ""


def test_bpm_difference_column_shows_pending_marker(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60151)
    _set_text_resource(song, tmp_path, in_sync=False)

    assert Column.BPM_DIFFERENCE.cell_display_data(song) == "…"


def test_bpm_difference_column_hides_zero_or_unavailable_values(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60152)
    _set_text_resource(song, tmp_path, in_sync=False)

    db.set_bpm_difference(song.song_id, 0)
    assert Column.BPM_DIFFERENCE.cell_display_data(song) == ""

    db.set_bpm_difference(song.song_id, None)
    assert Column.BPM_DIFFERENCE.cell_display_data(song) == ""


@pytest.mark.parametrize(
    ("column", "song_id", "expected"),
    [
        (Column.GAP_DIFFERENCE, SongId(60310), "GAP difference unavailable"),
        (Column.BPM_DIFFERENCE, SongId(60311), "BPM difference unavailable"),
    ],
)
def test_difference_tooltip_reports_unavailable_comparison(
    song: UsdbSong, tmp_path: Path, column: Column, song_id: SongId, expected: str
) -> None:
    song.song_id = song_id
    _set_text_resource(song, tmp_path, in_sync=False)
    if column == Column.GAP_DIFFERENCE:
        db.set_gap_difference(song_id, None)
    else:
        db.set_bpm_difference(song_id, None)

    assert expected in (_tooltip_data(song, column.index()) or "")


def test_zero_difference_tooltip_does_not_report_unavailable(
    song: UsdbSong, tmp_path: Path
) -> None:
    song.song_id = SongId(60312)
    _set_text_resource(song, tmp_path, in_sync=False)
    db.set_gap_difference(song.song_id, 0)

    assert _tooltip_data(song, Column.GAP_DIFFERENCE.index()) == (
        "Local GAP minus current USDB GAP, in milliseconds."
    )


def test_timing_difference_sort_uses_absolute_difference_descending(
    song: UsdbSong,
) -> None:
    ids = [SongId(60101), SongId(60102), SongId(60103), SongId(60104)]
    differences = [35, -120, 78, None]
    bpm_differences = [0.25, -1.5, 0.75, None]
    songs = []
    for song_id in ids:
        item = copy(song)
        item.song_id = song_id
        item.sync_meta = None
        songs.append(item)

    with db.managed_connection(":memory:"):
        for item, difference, bpm_difference in zip(
            songs, differences, bpm_differences, strict=True
        ):
            item.upsert()
            db.set_gap_difference(item.song_id, difference)
            db.set_bpm_difference(item.song_id, bpm_difference)

        sorted_ids = list(
            db.search_usdb_songs(
                db.SearchBuilder(order=db.SongOrder.GAP_DIFFERENCE, descending=True)
            )
        )
        sorted_bpm_ids = list(
            db.search_usdb_songs(
                db.SearchBuilder(order=db.SongOrder.BPM_DIFFERENCE, descending=True)
            )
        )

    assert sorted_ids == [ids[1], ids[2], ids[0], ids[3]]
    assert sorted_bpm_ids == [ids[1], ids[2], ids[0], ids[3]]


def test_clear_text_differences_resets_both_session_maps() -> None:
    song_id = SongId(60300)
    db.set_gap_difference(song_id, 25)
    db.set_bpm_difference(song_id, 1.5)

    db.clear_text_differences()

    assert not db.gap_difference_loaded(song_id)
    assert not db.bpm_difference_loaded(song_id)
