"""Tests for file operations."""

import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from usdb_syncer import file_operations
from usdb_syncer.file_operations import UnicodeForm

_nfc = UnicodeForm.NFC.normalize
_nfd = UnicodeForm.NFD.normalize


def _is_nfc(text: str) -> bool:
    return _nfc(text) == text


def _simulate_macos_exfat(
    monkeypatch: pytest.MonkeyPatch, lookup: Callable[[str], str] = _nfc
) -> None:
    """Simulate macOS on exFAT with NFC names stored.

    unlink and rmdir only succeed for NFC paths and never relative to a dir_fd
    (shutil.rmtree passes the listed, i.e. NFD, name there). lstat resolves a path
    via `lookup`, which by default finds the stored file by any form.
    """
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(file_operations.settings, "get_trash_files", lambda: False)
    real_lstat = os.lstat
    monkeypatch.setattr(os, "lstat", lambda path: real_lstat(lookup(os.fsdecode(path))))
    for name in ("unlink", "rmdir"):
        real = getattr(os, name)

        def fake(path, *, dir_fd=None, _real=real):  # type: ignore[no-untyped-def]
            if dir_fd is not None or not _is_nfc(os.fsdecode(path)):
                raise FileNotFoundError(path)
            _real(path)

        monkeypatch.setattr(os, name, fake)


def test_delete_file_by_other_normalization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _simulate_macos_exfat(monkeypatch)
    file = tmp_path / _nfc("Runął.txt")
    file.touch()
    file_operations.trash_or_delete_path(tmp_path / _nfd("Runął.txt"))
    assert not file.exists()


def test_delete_dir_with_entries_not_deletable_by_listed_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _simulate_macos_exfat(monkeypatch)
    folder = tmp_path / _nfc("Runął")
    (folder / "sub").mkdir(parents=True)
    (folder / _nfc("ä.txt")).touch()
    (folder / "sub" / _nfc("ö.txt")).touch()
    (folder / "link").symlink_to(folder / "sub")
    file_operations.trash_or_delete_path(folder)
    assert not folder.exists()


def _nfd_is_missing(path: str) -> str:
    return path if _is_nfc(path) else f"{path}.missing"


def _nfd_is_other_file(path: str) -> str:
    return path if _is_nfc(path) else f"{_nfc(path)}.other"


@pytest.mark.parametrize("lookup", [_nfd_is_missing, _nfd_is_other_file])
def test_delete_does_not_retry_if_other_form_is_another_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lookup: Callable[[str], str]
) -> None:
    file = tmp_path / _nfc("Runął.txt")
    file.touch()
    file.with_name(f"{file.name}.other").touch()
    _simulate_macos_exfat(monkeypatch, lookup)
    with pytest.raises(FileNotFoundError):
        file_operations.trash_or_delete_path(tmp_path / _nfd("Runął.txt"))
    assert file.exists()
