"""usdb_syncer's GUI."""

from collections.abc import Callable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import QFileDialog, QMainWindow

from usdb_syncer import (
    SongId,
    db,
    errors,
    events,
    settings,
    song_routines,
    usdb_id_file,
    utils,
)
from usdb_syncer.constants import Usdb
from usdb_syncer.gui import (
    cover_widget,
    external_deps_dialog,
    gui_utils,
    icons,
    notification,
    progress_bar,
    status_bar,
)
from usdb_syncer.gui import events as gui_events
from usdb_syncer.gui.about_dialog import AboutDialog
from usdb_syncer.gui.comment_dialog import CommentDialog
from usdb_syncer.gui.debug_console import DebugConsole
from usdb_syncer.gui.forms.MainWindow import Ui_MainWindow
from usdb_syncer.gui.licenses_dialog import LicensesDialog
from usdb_syncer.gui.meta_tags_dialog import MetaTagsDialog
from usdb_syncer.gui.previewer import Previewer
from usdb_syncer.gui.progress import run_with_progress
from usdb_syncer.gui.report_dialog import ReportDialog
from usdb_syncer.gui.search_tree.tree import FilterTree
from usdb_syncer.gui.settings_dialog import SettingsDialog
from usdb_syncer.gui.shortcuts import MainWindowShortcut, SongTableShortcut
from usdb_syncer.gui.song_table.song_table import SongTable
from usdb_syncer.gui.usdb_login_dialog import UsdbLoginDialog
from usdb_syncer.gui.usdb_upload_dialog import submit_or_reject_selected
from usdb_syncer.gui.webserver_dialog import WebserverDialog
from usdb_syncer.logger import logger, song_logger
from usdb_syncer.settings import Encoding
from usdb_syncer.song_loader import DownloadManager
from usdb_syncer.sync_meta import SyncMeta
from usdb_syncer.usdb_scraper import (
    SessionManager,
    UserRole,
    post_song_comment,
    post_song_rating,
)
from usdb_syncer.usdb_song import UsdbSong
from usdb_syncer.utils import AppPaths, open_path_or_file
from usdb_syncer.webserver import webserver


def _read_local_gap(path: Path) -> str | None:
    """Read an explicit #GAP value using the encodings supported for song text."""
    if (text := _read_local_text(path)) is None:
        return None
    return _parse_gap_header(text)


def _read_local_text(path: Path) -> str | None:
    """Read text using the encodings supported for local song files."""
    for encoding in (Encoding.UTF_8_BOM, Encoding.CP1252):
        try:
            return path.read_text(encoding=encoding.value, errors="strict")
        except UnicodeDecodeError:
            continue
        except OSError:
            return None
    return None


def _parse_gap_header(text: str) -> str | None:
    """Return a finite, explicit #GAP value from the text header."""
    for line in text.splitlines():
        if not line.startswith("#"):
            break
        header, separator, value = line[1:].partition(":")
        if separator and header.lower() == "gap" and (gap := value.strip()):
            try:
                parsed_gap = Decimal(gap.replace(",", "."))
            except InvalidOperation:
                continue
            if parsed_gap.is_finite():
                return gap
    return None


def _post_gap_comments(
    selected: list[UsdbSong],
    progress: utils.ProgressProxy,
    posted_gap_comments: set[tuple[SongId, Decimal]],
) -> tuple[int, int, int, bool]:
    """Post each changed local GAP once per application session."""
    progress.reset(
        f"Posting #GAP comments for {len(selected)} selected songs.",
        maximum=len(selected),
    )
    posted = skipped = failed = 0
    stopped = False
    for song in selected:
        try:
            progress.increase()
        except errors.AbortError:
            stopped = True
            break

        song_log = song_logger(song.song_id)
        try:
            gap, reason = _changed_local_gap(song)
        # Isolate failures to this song so the rest of the batch can continue.
        except Exception:  # noqa: BLE001
            failed += 1
            song_log.exception("Failed to read local text file for #GAP.")
            continue

        if reason:
            skipped += 1
            song_log.info(f"Skipped #GAP comment: {reason}.")
            continue

        assert gap is not None
        # This in-memory guard suppresses repeats only until the application exits.
        comment_key = (song.song_id, Decimal(gap.replace(",", ".")))
        if comment_key in posted_gap_comments:
            skipped += 1
            song_log.info(
                "Skipped #GAP comment: this song and GAP value were already posted "
                "during this session."
            )
            continue

        try:
            post_song_comment(song.song_id, f"#GAP: {gap}", "neutral")
        # Keep an unexpected failure on one POST from stopping the remaining songs.
        except Exception:  # noqa: BLE001
            failed += 1
            song_log.exception("Failed to post local #GAP comment.")
        else:
            posted += 1
            posted_gap_comments.add(comment_key)
    return posted, skipped, failed, stopped


def _changed_local_gap(song: UsdbSong) -> tuple[str | None, str | None]:
    """Return the local GAP and a skip reason if the text is not eligible."""
    if not (sync_meta := song.sync_meta):
        return None, "song is not local"
    if not (txt_resource := sync_meta.txt) or not txt_resource.file:
        return None, "no local text file is tracked"
    # Use the text icon's timestamp check, refreshing it for this batch.
    if txt_resource.file.is_in_sync(sync_meta.path.parent, force_check=True):
        return None, "local text file has no timestamp-detected changes"
    if not (txt_path := sync_meta.txt_path()) or not txt_path.is_file():
        return None, "local text file is missing"
    if (gap := _read_local_gap(txt_path)) is None:
        return None, "local text file has no readable #GAP value"
    return gap, None


class MainWindow(Ui_MainWindow, QMainWindow):
    """The app's main window and entry point to the GUI."""

    _cleaned_up = False

    def __init__(self) -> None:
        super().__init__()
        # Intentionally session-only: this set is recreated when the app starts.
        self._posted_gap_comments: set[tuple[SongId, Decimal]] = set()
        self.setupUi(self)
        self.tree = FilterTree(self)
        self.table = SongTable(self)
        self.progress_bar = progress_bar.ProgressBar(
            self.bar_download_progress, self.label_download_progress
        )
        self._statusbar = status_bar.StatusBar(self.statusbar)
        self._setup_log()
        self._setup_toolbar()
        self._setup_shortcuts()
        self._setup_song_dir()
        self.lineEdit_search.textChanged.connect(
            lambda txt: gui_events.TextFilterChanged(txt).post()
        )
        gui_events.SavedSearchRestored.subscribe(
            lambda event: self.lineEdit_search.setText(event.search.text)
        )
        gui_events.ThemeChanged.subscribe(self._on_theme_changed)
        gui_events.CurrentSongChanged.subscribe(self._on_current_song_changed)
        self._setup_buttons()
        self.cover = cover_widget.ScaledCoverLabel(self.dock_cover)
        self._current_song_id: int | None = None
        self._state_restored = False

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._state_restored:
            self._restore_state()
            self._state_restored = True

    def _focus_search(self) -> None:
        self.lineEdit_search.setFocus()
        self.lineEdit_search.selectAll()

    def _focus_filter_search(self) -> None:
        self.line_edit_search_filters.setFocus()
        self.line_edit_search_filters.selectAll()

    def _setup_log(self) -> None:
        self.plainTextEdit.setReadOnly(True)
        self._debugs: list[tuple[str, float]] = []
        self._infos: list[tuple[str, float]] = []
        self._warnings: list[tuple[str, float]] = []
        self._errors: list[tuple[str, float]] = []
        self.toolButton_debugs.toggled.connect(self._on_log_filter_changed)
        self.toolButton_infos.toggled.connect(self._on_log_filter_changed)
        self.toolButton_warnings.toggled.connect(self._on_log_filter_changed)
        self.toolButton_errors.toggled.connect(self._on_log_filter_changed)

    def _setup_toolbar(self) -> None:
        self.menu_view.addAction(self.dock_search.toggleViewAction())
        self.menu_view.addAction(self.dock_cover.toggleViewAction())
        self.menu_view.addAction(self.dock_log.toggleViewAction())
        for action, func, shortcut in (
            (
                self.action_songs_download,
                self.table.download_selection,
                SongTableShortcut.DOWNLOAD,
            ),
            (
                self.action_songs_abort,
                self.table.abort_selected_downloads,
                SongTableShortcut.ABORT_DOWNLOAD,
            ),
            (
                self.action_force_redownload,
                lambda: self.table.download_selection(force_redownload=True),
                None,
            ),
            (self.action_find_local_songs, self._select_local_songs, None),
            (self.action_refetch_song_list, self._refetch_song_list, None),
            (self.action_usdb_login, lambda: UsdbLoginDialog.load(self), None),
            (self.action_meta_tags, lambda: MetaTagsDialog(self).show(), None),
            (
                self.action_settings,
                lambda: SettingsDialog.load(self, self.table.current_song()),
                MainWindowShortcut.OPEN_PREFERENCES,
            ),
            (self.action_about, lambda: AboutDialog(self).show(), None),
            (self.action_licenses, lambda: LicensesDialog(self).show(), None),
            (self.action_webserver, lambda: WebserverDialog(self).show(), None),
            (
                self.action_generate_song_list,
                lambda: ReportDialog(self, self.table).show(),
                None,
            ),
            (self.action_import_usdb_ids, self._import_usdb_ids_from_files, None),
            (self.action_export_usdb_ids, self._export_usdb_ids_to_file, None),
            (
                self.action_show_log,
                lambda: open_path_or_file(AppPaths.log.parent),
                None,
            ),
            (self.action_show_in_usdb, self._show_current_song_in_usdb, None),
            (self.action_post_comment_in_usdb, self._show_comment_dialog, None),
            (self.action_submit_gap_comment, self._submit_gap_comments, None),
            (self.action_rate_1star, lambda: self._rate_in_usdb(1), None),
            (self.action_rate_2stars, lambda: self._rate_in_usdb(2), None),
            (self.action_rate_3stars, lambda: self._rate_in_usdb(3), None),
            (self.action_rate_4stars, lambda: self._rate_in_usdb(4), None),
            (self.action_rate_5stars, lambda: self._rate_in_usdb(5), None),
            (self.action_submit_to_usdb, self._submit_to_usdb, None),
            (self.action_open_song_folder, self._open_current_song_folder, None),
            (
                self.action_open_song_in_karedi,
                lambda: self._open_current_song_in_app(settings.SupportedApps.KAREDI),
                None,
            ),
            (
                self.action_open_song_in_performous,
                lambda: self._open_current_song_in_app(
                    settings.SupportedApps.PERFORMOUS
                ),
                None,
            ),
            (
                self.action_open_song_in_tune_perfect,
                lambda: self._open_current_song_in_app(
                    settings.SupportedApps.TUNE_PERFECT
                ),
                None,
            ),
            (
                self.action_open_song_in_ultrastar_manager,
                lambda: self._open_current_song_in_app(
                    settings.SupportedApps.ULTRASTAR_MANAGER
                ),
                None,
            ),
            (
                self.action_open_song_in_usdx,
                lambda: self._open_current_song_in_app(settings.SupportedApps.USDX),
                None,
            ),
            (
                self.action_open_song_in_vocaluxe,
                lambda: self._open_current_song_in_app(settings.SupportedApps.VOCALUXE),
                None,
            ),
            (
                self.action_open_song_in_yass_reloaded,
                lambda: self._open_current_song_in_app(
                    settings.SupportedApps.YASS_RELOADED
                ),
                None,
            ),
            (
                self.action_delete,
                self.table.delete_selected_songs,
                SongTableShortcut.TRASH_SONG,
            ),
            (
                self.action_pin,
                self.table.set_pin_selected_songs,
                SongTableShortcut.PIN_SONG,
            ),
            (self.action_preview, self._show_preview_dialog, SongTableShortcut.PREVIEW),
            (
                self.action_go_to_search,
                self._focus_search,
                MainWindowShortcut.GO_TO_SEARCH,
            ),
            (
                self.action_go_to_filter_search,
                self._focus_filter_search,
                MainWindowShortcut.GO_TO_FILTER_SEARCH,
            ),
            (
                self.action_go_to_song_table,
                self.table_view.setFocus,
                MainWindowShortcut.GO_TO_SONG_TABLE,
            ),
            (
                self.action_go_to_filters,
                self.search_view.setFocus,
                MainWindowShortcut.GO_TO_FILTERS,
            ),
            (
                self.action_go_to_open_song_menu,
                self._show_open_song_menu,
                SongTableShortcut.OPEN_SONG,
            ),
        ):
            action.triggered.connect(func)
            if shortcut:
                action.setShortcut(shortcut)
        self.menu_custom_data.aboutToShow.connect(self.table.build_custom_data_menu)

    def _setup_shortcuts(self) -> None:
        MainWindowShortcut.OPEN_DEBUG_CONSOLE.connect(
            self, lambda: DebugConsole(self).show()
        )
        SongTableShortcut.PLAY_SAMPLE.connect(
            self.table_view, self.table.on_play_or_stop_sample
        )

    def _setup_song_dir(self) -> None:
        self.song_dir = settings.get_song_dir()
        self.lineEdit_song_dir.setText(str(self.song_dir))

    def _setup_buttons(self) -> None:
        self.button_download.clicked.connect(self.table.download_selection)
        # no need to actually set shortcut because there is an identical action
        self.button_download.setToolTip(SongTableShortcut.DOWNLOAD)
        self.pushButton_select_song_dir.setShortcut(MainWindowShortcut.SELECT_FOLDER)
        self.pushButton_select_song_dir.clicked.connect(self._select_song_dir)
        self.pushButton_select_song_dir.setToolTip(MainWindowShortcut.SELECT_FOLDER)
        self.button_pause.setShortcut(MainWindowShortcut.PAUSE_DOWNLOAD)
        self.button_pause.clicked.connect(DownloadManager.set_pause)
        self.button_pause.setToolTip(MainWindowShortcut.PAUSE_DOWNLOAD)

    def _on_log_filter_changed(self) -> None:
        messages = []
        if self.toolButton_debugs.isChecked():
            messages += self._debugs
        if self.toolButton_infos.isChecked():
            messages += self._infos
        if self.toolButton_warnings.isChecked():
            messages += self._warnings
        if self.toolButton_errors.isChecked():
            messages += self._errors
        messages.sort(key=lambda m: m[1])
        self.plainTextEdit.setPlainText("\n".join(m[0] for m in messages))
        gui_utils.scroll_to_bottom(self.plainTextEdit)

    def log_to_text_edit(self, message: str, level: int, created: float) -> None:
        match level:
            case 40:
                self._errors.append((message, created))
                if self.toolButton_errors.isChecked():
                    self.plainTextEdit.appendPlainText(message)
            case 30:
                self._warnings.append((message, created))
                if self.toolButton_warnings.isChecked():
                    self.plainTextEdit.appendPlainText(message)
            case 20:
                self._infos.append((message, created))
                if self.toolButton_infos.isChecked():
                    self.plainTextEdit.appendPlainText(message)
            case 10:
                self._debugs.append((message, created))
                if self.toolButton_debugs.isChecked():
                    self.plainTextEdit.appendPlainText(message)

    def _select_local_songs(self) -> None:
        def on_done(songs: set[SongId]) -> None:
            self.table.set_selection_to_song_ids(songs)
            notification.success(f"Found {len(songs)} songs.")

        if directory := QFileDialog.getExistingDirectory(self, "Select Song Directory"):
            run_with_progress(
                lambda p: song_routines.find_local_songs(Path(directory), p),
                on_done=on_done,
            )

    def _refetch_song_list(self) -> None:
        def task(progress: utils.ProgressProxy) -> song_routines.LoadSongsResult:
            folder = settings.get_song_dir()
            return song_routines.load_available_songs_and_sync_meta(
                folder, True, progress
            )

        def on_done(result: song_routines.LoadSongsResult) -> None:
            notification.report_load_song_result(result)
            self.table.end_reset()
            self.table.search_songs()

        def on_error(error: Exception) -> None:
            self.table.end_reset()
            raise error

        def on_abort() -> None:
            self.table.end_reset()

        self.table.begin_reset()
        run_with_progress(task, on_done, on_error, on_abort)

    def _select_song_dir(self) -> None:
        song_dir = QFileDialog.getExistingDirectory(self, "Select Song Directory")
        if not song_dir:
            return
        path = Path(song_dir).resolve(strict=True)

        def task(progress: utils.ProgressProxy) -> None:
            with db.transaction():
                song_routines.synchronize_sync_meta_folder(path, True, progress)
                SyncMeta.reset_active(path)

        def on_done(_: None) -> None:
            self.lineEdit_song_dir.setText(str(path))
            settings.set_song_dir(path)
            UsdbSong.clear_cache()
            events.SongDirChanged(path).post()

        run_with_progress(task=task, on_done=on_done)

    def _import_usdb_ids_from_files(self) -> None:
        file_list = QFileDialog.getOpenFileNames(
            self,
            caption="Select one or more files to import USDB IDs from",
            dir=str(Path.cwd()),
            filter=(
                "JSON, USDB IDs, Weblinks (*.json *.usdb_ids *.url *.webloc *.desktop)"
            ),
        )[0]
        if not file_list:
            notification.error("No files selected to import USDB IDs from.")
            return
        paths = [Path(f) for f in file_list]
        if available := usdb_id_file.get_available_song_ids_from_files(paths):
            self.table.set_selection_to_song_ids(available)
            notification.success(f"Selected {len(available)} songs from file.")

    def _export_usdb_ids_to_file(self) -> None:
        selected_ids = [song.song_id for song in self.table.selected_songs()]
        if not selected_ids:
            notification.error("No songs selected to export USDB IDs from.")
            return

        # Note: automatically checks if file already exists
        path = QFileDialog.getSaveFileName(
            self,
            caption="Select export file for USDB IDs",
            dir=str(Path.cwd()),
            filter="USDB ID File (*.usdb_ids)",
        )[0]
        if not path:
            return

        usdb_id_file.write_usdb_id_file(Path(path), selected_ids)
        notification.success(f"Exported {len(selected_ids)} USDB IDs.")
        logger.info(f"Exported {len(selected_ids)} USDB IDs to {path}.")

    def _show_current_song_in_usdb(self) -> None:
        if song := self.table.current_song():
            logger.debug(f"Opening song page #{song.song_id} in webbrowser.")
            utils.open_url_in_browser(f"{Usdb.DETAIL_URL}{song.song_id:d}")
        else:
            notification.error("No current song.")

    def _show_comment_dialog(self) -> None:
        song = self.table.current_song()
        if song:
            CommentDialog(self, song).show()
        else:
            logger.debug("Not opening comment dialog: no song selected.")

    def _submit_gap_comments(self) -> None:
        selected = list(self.table.selected_songs())
        if not selected:
            notification.error("No songs selected.")
            return

        def on_done(result: tuple[int, int, int, bool]) -> None:
            posted, skipped, failed, stopped = result
            message = (
                f"Posted {posted} #GAP comment(s); skipped {skipped}; failed {failed}."
            )
            if stopped:
                message += " Stopped before all selected songs were processed."
            if failed:
                notification.error(f"{message} See the log for details.")
            elif skipped or stopped:
                notification.warning(message)
            else:
                notification.success(message)

        run_with_progress(
            lambda progress: _post_gap_comments(
                selected, progress, self._posted_gap_comments
            ),
            on_done=on_done,
        )

    def _show_preview_dialog(self) -> None:
        song = self.table.current_song()
        if song:
            external_deps_dialog.check_external_deps(
                self, lambda: Previewer.load_song(song)
            )

    def _rate_in_usdb(self, stars: int) -> None:
        song = self.table.current_song()
        if song:
            post_song_rating(song.song_id, stars)
        else:
            logger.debug("Not rating song: no song selected.")

    def _submit_to_usdb(self) -> None:
        """Submit song changes to USDB.

        Normal users may only submit one song at a time (the currently selected song).
        Moderators may submit all selected songs.
        """
        if not (user := SessionManager.get_user()):
            notification.error("Not logged in to USDB. Song submission skipped.")
            return

        if user.role == UserRole.USER:
            selected = [s] if (s := self.table.current_song()) else []
        else:
            selected = list(self.table.selected_songs())

        submit_or_reject_selected(self, selected)

    def _open_current_song(self, action: Callable[[Path], None]) -> None:
        if song := self.table.current_song():
            if song.sync_meta:
                if song.sync_meta.path.exists():
                    action(song.sync_meta.path.parent)
                else:
                    with db.transaction():
                        song.remove_sync_meta()
                    events.SongsChanged([song.song_id])
                    notification.error("Song does not exist locally anymore.")
            else:
                notification.error("Song does not exist locally.")
        else:
            notification.error("No current song.")

    def _open_current_song_folder(self) -> None:
        self._open_current_song(open_path_or_file)

    def _open_current_song_in_app(self, app: settings.SupportedApps) -> None:
        self._open_current_song(lambda path: utils.open_external_app(app, path))

    def _show_open_song_menu(self) -> None:
        pos = self.mapToGlobal(self.rect().center())
        self.menu_open_song_in.popup(pos)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        def cleanup(progress: utils.ProgressProxy) -> None:
            DownloadManager.quit(progress)
            webserver.stop()

        def on_done(*_args: Any) -> None:
            self.table.save_state()
            self._save_state()
            db.close()
            self._cleaned_up = True
            logger.debug("Closing after cleanup.")
            self.close()

        if self._cleaned_up:
            logger.debug("Accepting close event.")
            event.accept()
        else:
            logger.debug("Close event deferred, cleaning up ...")
            events.Shutdown().post()
            run_with_progress(cleanup, on_done=on_done, on_error=on_done)
            event.ignore()

    def _restore_state(self) -> None:
        self.restoreGeometry(settings.get_geometry_main_window())
        self.restoreState(settings.get_state_main_window())

    def _save_state(self) -> None:
        settings.set_geometry_main_window(self.saveGeometry())
        settings.set_state_main_window(self.saveState())

    def _on_theme_changed(self, event: gui_events.ThemeChanged) -> None:
        key = event.theme.KEY
        self.toolButton_debugs.setIcon(icons.Icon.BUG.icon(key))
        self.toolButton_infos.setIcon(icons.Icon.INFO.icon(key))
        self.toolButton_warnings.setIcon(icons.Icon.WARNING.icon(key))
        self.toolButton_errors.setIcon(icons.Icon.ERROR.icon(key))
        self.button_download.setIcon(icons.Icon.DOWNLOAD.icon(key))
        self.button_pause.setIcon(icons.Icon.PAUSE_REMOTE.icon(key))
        self.pushButton_select_song_dir.setIcon(icons.Icon.SONG_FOLDER.icon(key))
        self.action_settings.setIcon(icons.Icon.SETTINGS.icon(key))
        self.action_meta_tags.setIcon(icons.Icon.META_TAGS.icon(key))
        self.action_generate_song_list.setIcon(icons.Icon.REPORT.icon(key))
        self.action_webserver.setIcon(icons.Icon.SERVER.icon(key))
        self.action_usdb_login.setIcon(icons.Icon.USDB.icon(key))
        self.action_refetch_song_list.setIcon(icons.Icon.CHECK_FOR_UPDATE.icon(key))
        self.action_show_log.setIcon(icons.Icon.LOG.icon(key))
        self.action_songs_download.setIcon(icons.Icon.DOWNLOAD.icon(key))
        self.action_songs_abort.setIcon(icons.Icon.ABORT.icon(key))
        self.action_force_redownload.setIcon(icons.Icon.DOWNLOAD_FORCE.icon(key))
        self.action_show_in_usdb.setIcon(icons.Icon.USDB.icon(key))
        self.action_post_comment_in_usdb.setIcon(icons.Icon.COMMENT.icon(key))
        self.action_submit_gap_comment.setIcon(icons.Icon.COMMENT.icon(key))
        self.menu_rate_song_on_usdb.setIcon(icons.Icon.RATING.icon(key))
        self.action_open_song_folder.setIcon(icons.Icon.SONG_FOLDER.icon(key))
        self.menu_open_song_in.setIcon(icons.Icon.OPEN_SONG_WITH.icon(key))
        self.menu_custom_data.setIcon(icons.Icon.CUSTOM_DATA.icon(key))
        self.action_pin.setIcon(icons.Icon.PIN.icon(key))
        self.action_delete.setIcon(icons.Icon.DELETE.icon(key))
        self.action_submit_to_usdb.setIcon(icons.Icon.UPLOAD.icon(key))
        self.action_open_song_in_usdx.setIcon(icons.Icon.USDX.icon(key))
        self.action_open_song_in_vocaluxe.setIcon(icons.Icon.VOCALUXE.icon(key))
        self.action_open_song_in_performous.setIcon(icons.Icon.PERFORMOUS.icon(key))
        self.action_open_song_in_tune_perfect.setIcon(icons.Icon.TUNE_PERFECT.icon(key))
        self.action_open_song_in_yass_reloaded.setIcon(
            icons.Icon.YASS_RELOADED.icon(key)
        )
        self.action_open_song_in_karedi.setIcon(icons.Icon.KAREDI.icon(key))
        self.action_open_song_in_ultrastar_manager.setIcon(
            icons.Icon.ULTRASTAR_MANAGER.icon(key)
        )
        self.action_find_local_songs.setIcon(icons.Icon.DATABASE.icon(key))
        self.action_import_usdb_ids.setIcon(icons.Icon.FILE_IMPORT.icon(key))
        self.action_export_usdb_ids.setIcon(icons.Icon.FILE_EXPORT.icon(key))
        self.action_preview.setIcon(icons.Icon.ULTRASTAR_GAME.icon(key))
        self.action_licenses.setIcon(icons.Icon.PUZZLE.icon(key))

    def _on_current_song_changed(self, event: gui_events.CurrentSongChanged) -> None:
        song = event.song
        for action in self.menu_songs.actions():
            action.setEnabled(bool(song))
        if not song:
            return
        for action in (
            self.action_submit_to_usdb,
            self.action_open_song_folder,
            self.menu_open_song_in,
            self.action_open_song_in_karedi,
            self.action_open_song_in_performous,
            self.action_open_song_in_tune_perfect,
            self.action_open_song_in_ultrastar_manager,
            self.action_open_song_in_usdx,
            self.action_open_song_in_vocaluxe,
            self.action_open_song_in_yass_reloaded,
            self.action_delete,
            self.action_pin,
            self.menu_custom_data,
        ):
            action.setEnabled(song.is_local())
        self.action_pin.setChecked(song.is_pinned())
        self.action_songs_abort.setEnabled(song.status.can_be_aborted())
