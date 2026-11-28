"""Fetch USDB GAP values for local text files with timestamp changes."""

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal, Slot

from usdb_syncer import SongId
from usdb_syncer.logger import song_logger
from usdb_syncer.song_txt import SongTxt
from usdb_syncer.usdb_scraper import get_notes


def calculate_gap_difference(song_id: SongId, local_path: Path) -> int | None:
    """Return local GAP minus current USDB GAP in milliseconds."""
    logger = song_logger(song_id)
    local_txt = SongTxt.try_from_file(local_path, logger)
    if not local_txt:
        return None
    remote_str = get_notes(song_id, logger)
    remote_txt = SongTxt.try_parse(remote_str, logger) if remote_str else None
    if remote_txt:
        return local_txt.headers.gap - remote_txt.headers.gap
    return None


class GapDifferenceLoaderSignals(QObject):
    """Signals emitted while loading GAP differences in the background."""

    loaded = Signal(int, object)
    finished = Signal()


class GapDifferenceLoaderReceiver(QObject):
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


class GapDifferenceLoader(QRunnable):
    """Fetch and compare local and current USDB GAP values sequentially."""

    def __init__(
        self, candidates: list[tuple[SongId, Path]], signals: GapDifferenceLoaderSignals
    ) -> None:
        super().__init__()
        self.candidates = candidates
        self.signals = signals

    def run(self) -> None:
        for song_id, local_path in self.candidates:
            logger = song_logger(song_id)
            difference = None
            try:
                difference = calculate_gap_difference(song_id, local_path)
            except Exception:
                logger.exception("Failed to compare local GAP with USDB.")
            self.signals.loaded.emit(int(song_id), difference)
        self.signals.finished.emit()
