"""Fetch USDB text values for local text files with timestamp changes."""

from collections.abc import Callable
from pathlib import Path
from threading import Event
from typing import NamedTuple

import requests
from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from usdb_syncer import SongId, errors
from usdb_syncer.logger import song_logger
from usdb_syncer.song_txt import SongTxt
from usdb_syncer.usdb_scraper import get_notes

TEXT_DIFFERENCE_REQUEST_TIMEOUT = 3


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
    remote_str = get_notes(
        song_id, logger, timeout=TEXT_DIFFERENCE_REQUEST_TIMEOUT, retry_timeout=True
    )
    remote_txt = SongTxt.try_parse(remote_str, logger) if remote_str else None
    if remote_txt:
        return TextDifferences(
            gap=local_txt.headers.gap - remote_txt.headers.gap,
            bpm=round(local_txt.headers.bpm.value - remote_txt.headers.bpm.value, 2),
        )
    return TextDifferences(None, None)


class TextDifferencesLoaderSignals(QObject):
    """Signals emitted while loading text timing differences in the background."""

    loaded = Signal(int, int, object)
    progress = Signal(int, int, int)
    finished = Signal(int)


class TextDifferencesLoaderReceiver(QObject):
    """Dispatch loader results to the GUI thread before updating the table."""

    def __init__(
        self,
        on_loaded: Callable[[int, int, object], None],
        on_progress: Callable[[int, int, int], None],
        on_finished: Callable[[int], None],
        parent: QObject,
    ) -> None:
        super().__init__(parent)
        self._on_loaded = on_loaded
        self._on_progress = on_progress
        self._on_finished = on_finished

    @Slot(int, int, object)
    def loaded(self, generation: int, song_id: int, difference: object) -> None:
        self._on_loaded(generation, song_id, difference)

    @Slot(int, int, int)
    def progress(self, generation: int, completed: int, total: int) -> None:
        self._on_progress(generation, completed, total)

    @Slot(int)
    def finished(self, generation: int) -> None:
        self._on_finished(generation)


class TextDifferencesLoader(QRunnable):
    """Fetch each changed song's USDB text once and compare its GAP and BPM."""

    def __init__(
        self,
        generation: int,
        candidates: list[tuple[SongId, Path]],
        signals: TextDifferencesLoaderSignals,
        cancel_event: Event,
    ) -> None:
        super().__init__()
        self.generation = generation
        self.candidates = candidates
        self.signals = signals
        self.cancel_event = cancel_event

    def run(self) -> None:
        for index, (song_id, local_path) in enumerate(self.candidates):
            if self.cancel_event.is_set():
                break
            logger = song_logger(song_id)
            differences = TextDifferences(None, None)
            stop_after_song = False
            try:
                differences = calculate_text_differences(song_id, local_path)
            except (requests.RequestException, errors.UsdbLoginError):
                logger.exception(
                    "USDB request failed; stopping text comparisons for this refresh."
                )
                stop_after_song = True
            except Exception:
                logger.exception("Failed to compare local timing with USDB.")
            if self.cancel_event.is_set():
                break
            self.signals.loaded.emit(self.generation, int(song_id), differences)
            self.signals.progress.emit(
                self.generation, index + 1, len(self.candidates)
            )
            if stop_after_song:
                # Mark unattempted songs unavailable instead of leaving pending dots.
                unavailable = TextDifferences(None, None)
                for remaining_song_id, _ in self.candidates[index + 1 :]:
                    if self.cancel_event.is_set():
                        break
                    self.signals.loaded.emit(
                        self.generation, int(remaining_song_id), unavailable
                    )
                break
        self.signals.finished.emit(self.generation)
