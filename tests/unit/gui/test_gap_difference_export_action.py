"""Tests for the GAP/BPM difference export menu action."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from usdb_syncer.gui import mw


@pytest.mark.parametrize(
    "write_error",
    [PermissionError("read-only destination"), OSError(28, "No space left on device")],
)
def test_export_write_error_is_logged_and_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, write_error: OSError
) -> None:
    export_path = tmp_path / "gap-bpm-differences.txt"
    logged: list[str] = []
    notifications: list[str] = []

    class TestLogger:
        @staticmethod
        def exception(message: str) -> None:
            logged.append(message)

    def fail_to_write(_path: Path, _contents: str, *, encoding: str) -> int:
        raise write_error

    monkeypatch.setattr(
        mw,
        "QFileDialog",
        SimpleNamespace(
            getSaveFileName=lambda *_args, **_kwargs: (
                str(export_path),
                "Text File (*.txt)",
            )
        ),
    )
    monkeypatch.setattr(mw.settings, "get_song_dir", lambda: tmp_path / "songs")
    monkeypatch.setattr(mw.db, "all_local_usdb_songs", list)
    monkeypatch.setattr(mw.Path, "write_text", fail_to_write)
    monkeypatch.setattr(mw, "logger", TestLogger())
    monkeypatch.setattr(mw.notification, "error", notifications.append)
    monkeypatch.setattr(
        mw.notification,
        "success",
        lambda _message: pytest.fail("An export write error must not report success."),
    )

    mw.MainWindow._export_gap_differences_to_file(object())

    assert logged == [f"Failed to write GAP/BPM difference report to {export_path}."]
    assert notifications == [
        f"Could not write GAP/BPM difference report to {export_path}. "
        "See the log for details."
    ]
