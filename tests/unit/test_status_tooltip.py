"""Tests for song status tooltips."""

from pathlib import Path

from usdb_syncer import settings
from usdb_syncer.db import JobStatus
from usdb_syncer.gui.song_table.table_model import status_tooltip
from usdb_syncer.sync_meta import (
    Resource,
    ResourceFile,
    ResourceFileAudio,
    ResourceFileImage,
    ResourceFileText,
    ResourceFileVideo,
)


def test_status_tooltip_shows_image_dimensions(tmp_path: Path) -> None:
    image = ResourceFileImage(
        "cover.jpg", 0, "https://example.com/cover.jpg", width=640, height=480
    )
    image._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, image), tmp_path)

    assert tooltip == "cover.jpg (640x480)"


def test_status_tooltip_omits_unavailable_image_dimensions(tmp_path: Path) -> None:
    image = ResourceFileImage("cover.jpg", 0, "https://example.com/cover.jpg")
    image._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, image), tmp_path)

    assert tooltip == "cover.jpg"


def test_status_tooltip_omits_dimensions_for_non_image_resources(
    tmp_path: Path,
) -> None:
    file = ResourceFile("song.mp3", 0, "https://example.com/song.mp3")
    file._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, file), tmp_path)

    assert tooltip == "song.mp3"


def test_status_tooltip_shows_text_encoding_and_newline(tmp_path: Path) -> None:
    text = ResourceFileText(
        "song.txt",
        0,
        "https://example.com/song.txt",
        encoding=settings.Encoding.UTF_8,
        newline=settings.Newline.CRLF,
    )
    text._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, text), tmp_path)

    assert tooltip == "song.txt (UTF-8, Windows (CRLF))"


def test_status_tooltip_shows_audio_duration(tmp_path: Path) -> None:
    audio = ResourceFileAudio(
        "song.mp3", 0, "https://example.com/song.mp3", duration=225.8, codec="mp3"
    )
    audio._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, audio), tmp_path)

    assert tooltip == "song.mp3 (03:45)"


def test_status_tooltip_omits_unavailable_audio_duration(tmp_path: Path) -> None:
    audio = ResourceFileAudio("song.mp3", 0, "https://example.com/song.mp3")
    audio._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, audio), tmp_path)

    assert tooltip == "song.mp3"


def test_status_tooltip_shows_video_duration(tmp_path: Path) -> None:
    video = ResourceFileVideo(
        "video.mp4", 0, "https://example.com/video.mp4", duration=225.8, codec="h264"
    )
    video._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, video), tmp_path)

    assert tooltip == "video.mp4 (03:45)"


def test_status_tooltip_omits_unavailable_video_duration(tmp_path: Path) -> None:
    video = ResourceFileVideo("video.mp4", 0, "https://example.com/video.mp4")
    video._is_in_sync = True

    tooltip = status_tooltip(Resource(JobStatus.SUCCESS, video), tmp_path)

    assert tooltip == "video.mp4"
