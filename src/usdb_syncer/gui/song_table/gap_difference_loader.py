"""Fetch USDB text values for local text files with timestamp changes."""

from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from usdb_syncer import SongId
from usdb_syncer.logger import song_logger
from usdb_syncer.song_txt import SongTxt
from usdb_syncer.usdb_scraper import get_notes


class TextDifferences(NamedTuple):
    """Local-minus-USDB timing differences parsed from one text comparison."""

    gap: int | None
    bpm: float | None


def calculate_text_differences(song_id: SongId, local_path: Path) -> TextDifferences:
    """Return local-minus-USDB GAP and BPM differences."""
    logger = song_logger(song_id)
    local_txt = SongTxt.try_from_file(local_path, logger)
    if not local_txt:
        return TextDifferences(None, None)
    remote_str = get_notes(song_id, logger)
    remote_txt = SongTxt.try_parse(remote_str, logger) if remote_str else None
    if remote_txt:
        return TextDifferences(
            gap=local_txt.headers.gap - remote_txt.headers.gap,
            bpm=round(local_txt.headers.bpm.value - remote_txt.headers.bpm.value, 2),
        )
    return TextDifferences(None, None)


class TextDifferencesLoaderSignals(QObject):
    """Signals emitted while loading text timing differences in the background."""

    loaded = Signal(int, object)
    finished = Signal()


class TextDifferencesLoaderReceiver(QObject):
    """Dispatch loader results to the GUI thread before updating the table."""

    def __init__(
        self,
        on_loaded: Callable[[int, object], None],
        on_finished: Callable[[], None],
        parent: QObject,
    ) -> None:
        super().__init__(parent)
        self._on_loaded = on_loaded
        self._on_finished = on_finished

    @Slot(int, object)
    def loaded(self, song_id: int, difference: object) -> None:
        self._on_loaded(song_id, difference)

    @Slot()
    def finished(self) -> None:
        self._on_finished()


class TextDifferencesLoader(QRunnable):
    """Fetch each changed song's USDB text once and compare its GAP and BPM."""

    def __init__(
        self,
        candidates: list[tuple[SongId, Path]],
        signals: TextDifferencesLoaderSignals,
    ) -> None:
        super().__init__()
        self.candidates = candidates
        self.signals = signals

    def run(self) -> None:
        for song_id, local_path in self.candidates:
            logger = song_logger(song_id)
            differences = TextDifferences(None, None)
            try:
                differences = calculate_text_differences(song_id, local_path)
            except Exception:
                logger.exception("Failed to compare local timing with USDB.")
            self.signals.loaded.emit(int(song_id), differences)
        self.signals.finished.emit()
