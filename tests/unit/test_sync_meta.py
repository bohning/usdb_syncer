"""Tests for SyncMeta."""

import json
from pathlib import Path

from PIL import Image

from usdb_syncer import settings
from usdb_syncer.db import JobStatus
from usdb_syncer.sync_meta import (
    AudioResource,
    ImageResource,
    Resource,
    ResourceFileAudio,
    ResourceFileImage,
    ResourceFileText,
    ResourceFileVideo,
    SyncMeta,
    SyncMetaEncoder,
    TextResource,
    VideoResource,
)
from usdb_syncer.usdb_song import UsdbSong


def test_v1_meta_file_roundtrip(resource_dir: Path) -> None:
    path = resource_dir.joinpath("meta_files", "-tDPmkDoxSc.usdb")
    meta = SyncMeta.try_from_file(path)
    assert meta
    meta_json = json.dumps(meta, cls=SyncMetaEncoder)
    with path.open(encoding="utf-8") as file:
        assert file.read() == meta_json


def test_pre_pin_v1_meta_file_roundtrip(resource_dir: Path) -> None:
    path = resource_dir.joinpath("meta_files", "r-Q6wyggsTg.usdb")
    meta = SyncMeta.try_from_file(path)
    assert meta
    meta_json = (
        json.dumps(meta, cls=SyncMetaEncoder)
        .replace(', "pinned": false', "")
        .replace(', "custom_data": {}', "")
        .replace(', "usdb_mtime": 0', "")
        .replace(', "status": "success"', "")
        .replace(', "vocals": null', "")
        .replace(', "instrumental": null', "")
    )
    with path.open(encoding="utf-8") as file:
        assert file.read() == meta_json


def test_image_dimensions_roundtrip_in_meta_file(
    song: UsdbSong, tmp_path: Path
) -> None:
    meta = song.sync_meta
    assert meta
    meta.path = tmp_path / meta.sync_meta_id.to_filename()
    meta.cover = Resource(
        JobStatus.SUCCESS,
        ResourceFileImage(
            "cover.jpg", 0, "https://example.com/cover.jpg", width=640, height=480
        ),
    )
    meta.synchronize_to_file()

    loaded = SyncMeta.try_from_file(meta.path)

    assert loaded and isinstance(loaded.cover, ImageResource)
    assert loaded.cover and isinstance(loaded.cover.file, ResourceFileImage)
    assert loaded.cover.file.width == 640
    assert loaded.cover.file.height == 480


def test_image_file_new_reads_dimensions(tmp_path: Path) -> None:
    path = tmp_path / "image.png"
    Image.new("RGB", (320, 240)).save(path)

    image = ResourceFileImage.new(path, "https://example.com/image.png")

    assert image.width == 320
    assert image.height == 240


def test_audio_and_video_details_roundtrip_in_meta_file(
    song: UsdbSong, tmp_path: Path
) -> None:
    meta = song.sync_meta
    assert meta
    meta.path = tmp_path / meta.sync_meta_id.to_filename()
    meta.audio = AudioResource(
        JobStatus.SUCCESS,
        ResourceFileAudio(
            "audio.mp3",
            0,
            "https://example.com/audio.mp3",
            duration=123.45,
            codec="mp3",
        ),
    )
    meta.video = VideoResource(
        JobStatus.SUCCESS,
        ResourceFileVideo(
            "video.mp4",
            0,
            "https://example.com/video.mp4",
            duration=123.45,
            codec="h264",
        ),
    )
    meta.synchronize_to_file()

    loaded = SyncMeta.try_from_file(meta.path)

    assert loaded and isinstance(loaded.audio, AudioResource)
    assert loaded.audio.file and isinstance(loaded.audio.file, ResourceFileAudio)
    assert loaded.audio.file.duration == 123.45
    assert loaded.audio.file.codec == "mp3"
    assert loaded.video and isinstance(loaded.video, VideoResource)
    assert loaded.video.file and isinstance(loaded.video.file, ResourceFileVideo)
    assert loaded.video.file.duration == 123.45
    assert loaded.video.file.codec == "h264"


def test_text_encoding_and_newline_roundtrip_in_meta_file(
    song: UsdbSong, tmp_path: Path
) -> None:
    meta = song.sync_meta
    assert meta
    meta.path = tmp_path / meta.sync_meta_id.to_filename()
    meta.txt = TextResource(
        JobStatus.SUCCESS,
        ResourceFileText(
            "song.txt",
            0,
            "https://example.com/song.txt",
            encoding=settings.Encoding.UTF_8_BOM,
            newline=settings.Newline.CRLF,
        ),
    )
    meta.synchronize_to_file()

    loaded = SyncMeta.try_from_file(meta.path)

    assert loaded and isinstance(loaded.txt, TextResource)
    assert loaded.txt.file and isinstance(loaded.txt.file, ResourceFileText)
    assert loaded.txt.file.encoding is settings.Encoding.UTF_8_BOM
    assert loaded.txt.file.newline is settings.Newline.CRLF
