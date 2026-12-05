"""Tests for song preview playback state."""

from pathlib import Path

import pytest

from usdb_syncer.gui.previewer import Seconds, _PlayState
from usdb_syncer.logger import logger
from usdb_syncer.song_txt import SongTxt


@pytest.mark.parametrize(
    ("gap_and_previewstart", "expected_start"),
    [
        ("#GAP:-23000", 0.0),
        ("#GAP:-23000\n#PREVIEWSTART:5", 5.0),
        ("#GAP:-23000\n#PREVIEWSTART:-5", 0.0),
    ],
)
def test_initial_playback_time_is_not_negative(
    resource_dir: Path, gap_and_previewstart: str, expected_start: float
) -> None:
    notes_path = resource_dir / "txt" / "normalized" / "regular.txt"
    contents = notes_path.read_text(encoding="utf-8").replace(
        "#GAP:12345", gap_and_previewstart
    )
    txt = SongTxt.parse(contents, logger)

    state = _PlayState.new(txt, None)

    assert state.current_video_time == Seconds(expected_start)
    if expected_start == 0.0:
        assert state.lines[0].start < 0
