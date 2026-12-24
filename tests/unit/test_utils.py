"""Tests for utils."""

import plistlib
from pathlib import Path

import pytest

from usdb_syncer import settings, utils
from usdb_syncer.utils import (
    extract_youtube_id,
    get_macos_bundle_executable,
    open_external_app,
    resource_file_ending,
)

FAKE_YOUTUBE_ID = "fake_YT-id0"
FAKE_LD_LIBRARY_PATH = "/tmp/_MEI12345:/usr/lib:/usr/local/lib"  # noqa: S108


def test_extract_youtube_id(resource_dir: Path) -> None:
    with resource_dir.joinpath("youtube_urls.txt").open(encoding="utf-8") as file:
        urls = file.read().splitlines()
    for url in urls:
        assert extract_youtube_id(url) == FAKE_YOUTUBE_ID


@pytest.mark.parametrize(
    "name,expected",
    [
        ("artist - title.mp3", ".mp3"),
        ("artist - title.mp3.m4a", ".m4a"),
        ("artist - title [BG].JPG", " [BG].JPG"),
    ],
)
def test_resource_file_ending(name: str, expected: str) -> None:
    assert resource_file_ending(name) == expected


def _make_bundle(tmp_path: Path, info_plist: bytes) -> Path:
    bundle = tmp_path / "Some App.app"
    macos = bundle / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    (macos / "some-binary").touch()
    (bundle / "Contents" / "Info.plist").write_bytes(info_plist)
    return bundle


@pytest.mark.parametrize("fmt", [plistlib.FMT_XML, plistlib.FMT_BINARY])
def test_get_macos_bundle_executable(tmp_path: Path, fmt: plistlib.PlistFormat) -> None:
    info = plistlib.dumps({"CFBundleExecutable": "some-binary"}, fmt=fmt)
    bundle = _make_bundle(tmp_path, info)
    expected = bundle / "Contents" / "MacOS" / "some-binary"
    assert get_macos_bundle_executable(bundle) == expected


@pytest.mark.parametrize(
    "info_plist",
    [
        b"",
        b"not a plist",
        b"<?xml version='1.0'?><plist><dict>",
        plistlib.dumps({}),
        plistlib.dumps({"CFBundleExecutable": ""}),
        plistlib.dumps({"CFBundleExecutable": 1}),
        plistlib.dumps({"CFBundleExecutable": "missing"}),
    ],
)
def test_get_macos_bundle_executable_invalid(tmp_path: Path, info_plist: bytes) -> None:
    assert get_macos_bundle_executable(_make_bundle(tmp_path, info_plist)) is None


def test_get_macos_bundle_executable_without_plist(tmp_path: Path) -> None:
    assert get_macos_bundle_executable(tmp_path / "Missing.app") is None


@pytest.fixture
def started_commands(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    commands: list[list[str]] = []
    monkeypatch.setattr(utils, "start_process_detached", commands.append)
    return commands


@pytest.mark.parametrize("saved_path", ["", "Contents/MacOS/some-binary"])
def test_open_external_app_macos_bundle(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    started_commands: list[list[str]],
    saved_path: str,
) -> None:
    info = plistlib.dumps({"CFBundleExecutable": "some-binary"})
    bundle = _make_bundle(tmp_path, info)
    monkeypatch.setattr(settings, "get_app_path", lambda _: bundle / saved_path)
    open_external_app(settings.SupportedApps.TUNE_PERFECT, tmp_path)
    binary = bundle / "Contents" / "MacOS" / "some-binary"
    assert started_commands == [[str(binary), "--songpath", str(tmp_path)]]


def test_open_external_app_invalid_macos_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started_commands: list[list[str]]
) -> None:
    bundle = _make_bundle(tmp_path, b"")
    monkeypatch.setattr(settings, "get_app_path", lambda _: bundle)
    open_external_app(settings.SupportedApps.TUNE_PERFECT, tmp_path)
    assert started_commands == []
