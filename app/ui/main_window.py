"""Main window: server toolbar, sidebar navigation, page stack, dockable diagnostics, status bar.

The sidebar can be hidden (View > Sidebar > Show sidebar, Ctrl+B) and its pages
reordered or hidden (View > Sidebar > Arrange pages…); both are remembered per
user with the window layout.
"""

from __future__ import annotations

import json
import logging
from collections import deque
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QStackedWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from ..context import AppContext
from ..project import ProjectProfile
from .dialogs.about import AboutDialog
from .dialogs.arrange_pages import ArrangePagesDialog
from .dialogs.how_to import GUIDES, HowToDialog
from .registry import PageRegistry, PageSpec
from .server_controls import ServerControls
from .styles import theme
from .widgets.common import configure_table
from .widgets.table_models import Column, RecordTableModel

log = logging.getLogger(__name__)

def default_pages() -> list[PageSpec]:
    """Resolve every built-in page in default order.

    Used when no project profile is given.

    Returns:
        The page specs that could be imported.
    """
    return PageRegistry().select(None)[0]


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext, pages: list[PageSpec] | None = None,
                 profile: ProjectProfile | None = None) -> None:
        """Build the sidebar, page stack, docks, menus and status bar.

        The saved window layout and page are restored afterwards.

        Args:
            ctx: Application context passed to every page.
            pages: Pages to show, in navigation order; defaults to every
                built-in page.
            profile: Project profile for titles and the start page; defaults to
                the built-in profile.
        """
        super().__init__()
        self.ctx = ctx
        self.profile = profile or ProjectProfile()
        self.page_specs = pages if pages is not None else default_pages()
        self.setWindowTitle(self.profile.app_name)
        self.resize(1440, 900)
        self.setDockOptions(QMainWindow.DockOption.AllowTabbedDocks | QMainWindow.DockOption.AnimatedDocks)

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(210)
        sv = QVBoxLayout(sidebar)
        sv.setContentsMargins(0, 0, 0, 0)
        title = QLabel(self.profile.app_name)
        title.setWordWrap(True)
        title.setObjectName("AppTitle")
        subtitle = QLabel(self.profile.app_subtitle)
        subtitle.setObjectName("AppSubtitle")
        sv.addWidget(title)
        sv.addWidget(subtitle)
        self.nav = QListWidget()
        self.nav.setObjectName("NavList")
        sv.addWidget(self.nav, 1)
        root.addWidget(sidebar)

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.sidebar = sidebar
        self.pages: dict[str, QWidget] = {}          # by navigation title
        self.pages_by_key: dict[str, QWidget] = {}
        # The stack holds every page in profile order; the sidebar shows them in the user's order
        # (View > Sidebar > Arrange pages…), minus hidden ones. Each sidebar row stores its page key.
        for spec in self.page_specs:
            page = spec.resolve()(ctx)
            self.pages[spec.title] = page
            self.pages_by_key[spec.key] = page
            self.stack.addWidget(page)
        self.default_order = [s.key for s in self.page_specs]
        self.nav_order, self.hidden_pages = self._load_navigation()
        self.nav.currentRowChanged.connect(self._on_nav_row)

        self.server_controls = ServerControls(ctx, self)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.server_controls.build_toolbar())
        self._build_docks()
        self._build_menu()
        self._build_status_bar()
        self._rebuild_navigation()
        self._restore_layout()
        if self.nav.currentRow() < 0 and self.nav.count():
            self.nav.setCurrentRow(0)

    # -- navigation ---------------------------------------------------------
    def _load_navigation(self) -> tuple[list[str], set[str]]:
        """Read the saved sidebar order and hidden pages.

        Pages the saved order does not know (e.g. a new plugin) are appended.

        Returns:
            The order of every page key and the set of hidden keys.
        """
        settings = self._layout_settings()

        def keys(name: str) -> list[str]:
            try:
                value = json.loads(settings.value(name, "[]") or "[]")
            except (TypeError, ValueError):
                return []
            return [k for k in value if k in self.pages_by_key] if isinstance(value, list) else []

        order = keys("sidebar/order")
        order += [k for k in self.default_order if k not in order]
        hidden = set(keys("sidebar/hidden"))
        if hidden >= set(order):  # never hide everything
            hidden = set()
        return order, hidden

    def visible_page_keys(self) -> list[str]:
        """Return the keys shown in the sidebar, in sidebar order.

        Returns:
            Page keys.
        """
        return [k for k in self.nav_order if k not in self.hidden_pages]

    def current_page_key(self) -> str:
        """Return the key of the page on screen.

        Returns:
            The page key, or ``""`` when there is none.
        """
        page = self.stack.currentWidget()
        return next((k for k, p in self.pages_by_key.items() if p is page), "")

    def show_page(self, key: str) -> bool:
        """Select a page in the sidebar.

        Args:
            key: Page key.

        Returns:
            False if the page does not exist or is hidden.
        """
        keys = self.visible_page_keys()
        if key not in keys:
            return False
        self.nav.setCurrentRow(keys.index(key))
        return True

    def _on_nav_row(self, row: int) -> None:
        """Show the page of the selected sidebar row.

        Args:
            row: Sidebar row, or -1.
        """
        item = self.nav.item(row) if row >= 0 else None
        if item is not None:
            self.stack.setCurrentWidget(self.pages_by_key[item.data(Qt.ItemDataRole.UserRole)])

    def _rebuild_navigation(self) -> None:
        """Refill the sidebar and View menu from the order and hidden pages, keeping the current page."""
        current = self.current_page_key() if self.nav.count() else ""
        specs = {s.key: s for s in self.page_specs}
        self.nav.blockSignals(True)
        self.nav.clear()
        for index, key in enumerate(self.visible_page_keys(), start=1):
            spec = specs[key]
            item = QListWidgetItem(f"{index}  {spec.title}")
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(spec.description or f"{spec.key} ({spec.origin})")
            self.nav.addItem(item)
        self.nav.blockSignals(False)
        self._rebuild_view_menu()
        if not (current and self.show_page(current)) and self.nav.count():
            self.nav.setCurrentRow(0)

    def set_navigation(self, order: list[str], hidden: set[str]) -> None:
        """Apply and remember a sidebar order and the hidden pages.

        Args:
            order: Page keys in sidebar order (unknown keys are ignored; missing
                pages are appended).
            hidden: Keys to hide; ignored if it would hide every page.
        """
        order = [k for k in order if k in self.pages_by_key]
        self.nav_order = order + [k for k in self.default_order if k not in order]
        hidden = {k for k in hidden if k in self.pages_by_key}
        self.hidden_pages = set() if hidden >= set(self.nav_order) else hidden
        settings = self._layout_settings()
        settings.setValue("sidebar/order", json.dumps(self.nav_order))
        settings.setValue("sidebar/hidden", json.dumps(sorted(self.hidden_pages)))
        self._rebuild_navigation()

    def arrange_pages(self) -> bool:
        """Open the Arrange pages dialog and apply the result.

        Returns:
            True if a new arrangement was applied.
        """
        dialog = ArrangePagesDialog([(s.key, s.title) for s in self.page_specs], self.nav_order,
                                    self.hidden_pages, self.default_order, self)
        if dialog.exec() != ArrangePagesDialog.DialogCode.Accepted:
            return False
        self.set_navigation(dialog.order(), dialog.hidden())
        return True

    def set_sidebar_visible(self, visible: bool) -> None:
        """Show or hide the sidebar and remember the choice.

        Args:
            visible: True to show it.
        """
        self.sidebar.setVisible(visible)
        if self.sidebar_action.isChecked() != visible:
            self.sidebar_action.setChecked(visible)
        self._layout_settings().setValue("sidebar/visible", visible)

    # -- docks ------------------------------------------------------------
    def _build_docks(self) -> None:
        """Create the connection status and diagnostics docks and start their refresh timer."""
        self.status_model = RecordTableModel([
            Column("name", "Connection"),
            Column("state", "State", color=lambda s: theme.STATE_COLORS.get(s)),
            Column("rx", "RX"), Column("tx", "TX"),
        ])
        status_view = QTableView()
        status_view.setModel(self.status_model)
        configure_table(status_view)
        self.status_dock = QDockWidget("Connection Status", self)
        self.status_dock.setObjectName("ConnectionStatusDock")
        self.status_dock.setWidget(status_view)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.status_dock)

        self.log_console = QPlainTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setFont(theme.monospace_font(9))
        self.log_console.setMaximumBlockCount(2000)
        self.log_dock = QDockWidget("Diagnostics", self)
        self.log_dock.setObjectName("DiagnosticsDock")
        self.log_dock.setWidget(self.log_console)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)
        # Kept so the lines can be redrawn in the new colours after a theme change.
        self._log_entries: deque[dict] = deque(maxlen=2000)
        self.ctx.log_emitter.record_logged.connect(self._append_log)
        self.ctx.connections.error_occurred.connect(self._on_connection_error)

        self._dock_timer = QTimer(self)
        self._dock_timer.setInterval(500)
        self._dock_timer.timeout.connect(self._refresh_status_dock)
        self._dock_timer.start()

    def _append_log(self, entry: dict, keep: bool = True) -> None:
        """Append one log record to the diagnostics console, coloured by level.

        Args:
            entry: Record dict from the Qt log handler.
            keep: Remember the record for redrawing after a theme change.
        """
        if keep:
            self._log_entries.append(entry)
        color = theme.LOG_LEVEL_COLORS.get(entry["level"], theme.TEXT)
        from ..core.logging_setup import format_context
        context = f"  {format_context(entry['context'])}" if entry["context"] else ""
        from .widgets.table_models import format_timestamp
        # Same layout as the log file, with just the time of day.
        line = f"{format_timestamp(entry['timestamp'])} [{entry['level']}] {entry['message']}{context}"
        self.log_console.appendHtml(
            f'<span style="color:{color}; white-space:pre">{_escape_html(line)}</span>'
        )

    def _on_connection_error(self, connection_id: int, message: str) -> None:
        """Show a connection error in the status bar.

        Args:
            connection_id: Connection that failed.
            message: Error description.
        """
        config = self.ctx.connections.config(connection_id)
        name = config.name if config else str(connection_id)
        self.statusBar().showMessage(f"{name}: {message}", 6000)

    def _refresh_status_dock(self) -> None:
        """Refresh the connection status table and the status bar indicators.

        Skipped while the status dock is hidden.
        """
        if not self.status_dock.isVisible():
            return
        rows = []
        for c in self.ctx.connections.runtime_configs() + self.ctx.connections.configs():
            ep = self.ctx.connections.endpoint(c.id)
            rows.append({"name": c.name, "state": self.ctx.connections.state(c.id).value,
                         "rx": ep.rx_bytes if ep else 0, "tx": ep.tx_bytes if ep else 0})
        self.status_model.set_records(rows)
        active = sum(1 for r in rows if r["state"] in ("Connected", "Listening"))
        self.conn_label.setText(f"● {active}/{len(rows)} active")
        self.conn_label.setStyleSheet(f"color: {theme.OK if active else theme.TEXT_DIM};")
        sid = self.ctx.capture.session_id
        self.rec_label.setText(f"● REC #{sid}" if sid else "")
        self.rec_label.setStyleSheet(f"color: {theme.ERROR};")

    # -- menu / status ----------------------------------------------------
    def _build_menu(self) -> None:
        """Build the File, View, Server and Help menus.

        The View menu lists the visible pages (``Ctrl+1`` … ``Ctrl+9``) and has
        a Sidebar submenu to show, hide and arrange the sidebar.
        """
        file_menu = self.menuBar().addMenu("&File")
        backup = QAction("Backup database", self)
        backup.triggered.connect(self._backup_database)
        file_menu.addAction(backup)
        file_menu.addSeparator()
        quit_action = QAction("Quit", self)
        quit_action.setShortcut(QKeySequence.StandardKey.Quit)
        quit_action.triggered.connect(self.close)
        file_menu.addAction(quit_action)

        self.view_menu = self.menuBar().addMenu("&View")
        self.sidebar_menu = QMenu("Sidebar", self)
        self.sidebar_action = QAction("Show sidebar", self)
        self.sidebar_action.setCheckable(True)
        self.sidebar_action.setChecked(True)
        self.sidebar_action.setShortcut(QKeySequence("Ctrl+B"))
        self.sidebar_action.toggled.connect(self.set_sidebar_visible)
        self.arrange_action = QAction("Arrange pages…", self)
        self.arrange_action.triggered.connect(self.arrange_pages)
        reset_action = QAction("Reset to default order", self)
        reset_action.triggered.connect(lambda: self.set_navigation(self.default_order, set()))
        self.sidebar_menu.addAction(self.sidebar_action)
        self.sidebar_menu.addSeparator()
        self.sidebar_menu.addAction(self.arrange_action)
        self.sidebar_menu.addAction(reset_action)
        self.page_actions: list[QAction] = []

        self.theme_menu = QMenu("Theme", self)
        group = QActionGroup(self)
        group.setExclusive(True)
        self.theme_actions: dict[str, QAction] = {}
        for mode, text in (("dark", "Dark"), ("light", "Light"), ("system", "System (follow the OS)")):
            action = QAction(text, self, checkable=True)
            action.setChecked(mode == theme.MODE)
            action.triggered.connect(lambda _c=False, m=mode: self.set_theme(m))
            group.addAction(action)
            self.theme_menu.addAction(action)
            self.theme_actions[mode] = action
        theme.notifier.changed.connect(self._on_theme_changed)

        server = self.server_controls
        server_menu = self.menuBar().addMenu("&Server")
        server_menu.addAction(server.start_action)
        server_menu.addAction(server.stop_action)
        server_menu.addSeparator()
        server_menu.addAction(server.configure_action)
        server_menu.addAction(server.load_action)
        server_menu.addAction(server.save_action)

        help_menu = self.menuBar().addMenu("&Help")
        self.how_to_menu = help_menu.addMenu("How to")
        for guide in GUIDES:
            if guide is None:
                self.how_to_menu.addSeparator()
                continue
            title, name = guide
            action = QAction(title, self)
            action.triggered.connect(lambda _c=False, n=name: self.show_how_to(n))
            self.how_to_menu.addAction(action)
        help_menu.addSeparator()
        about = QAction("About", self)
        about.triggered.connect(self.show_about)
        help_menu.addAction(about)
        self.how_to_dialog: HowToDialog | None = None

    def show_how_to(self, name: str) -> HowToDialog:
        """Open (or raise) the guide reader on one guide.

        Args:
            name: Guide file name in ``docs/guides``.

        Returns:
            The reader, which stays open beside the window.
        """
        if self.how_to_dialog is None:
            self.how_to_dialog = HowToDialog(self)
        self.how_to_dialog.show_guide(name)
        self.how_to_dialog.show()
        self.how_to_dialog.raise_()
        self.how_to_dialog.activateWindow()
        return self.how_to_dialog

    def _rebuild_view_menu(self) -> None:
        """Refill the View menu: visible pages, the Sidebar submenu, toolbar and docks."""
        self.view_menu.clear()
        for action in self.page_actions:
            action.deleteLater()
        self.page_actions = []
        specs = {s.key: s for s in self.page_specs}
        for i, key in enumerate(self.visible_page_keys()):
            action = QAction(specs[key].title, self)
            if i < 9:
                action.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            action.triggered.connect(lambda _c=False, k=key: self.show_page(k))
            self.view_menu.addAction(action)
            self.page_actions.append(action)
        self.view_menu.addSeparator()
        self.view_menu.addMenu(self.theme_menu)
        self.view_menu.addMenu(self.sidebar_menu)
        toolbar_action = self.server_controls.toolbar.toggleViewAction()
        toolbar_action.setText("Server toolbar")
        self.view_menu.addAction(toolbar_action)
        self.view_menu.addAction(self.status_dock.toggleViewAction())
        self.view_menu.addAction(self.log_dock.toggleViewAction())

    def set_theme(self, mode: str) -> None:
        """Switch to the dark, light or system theme now and remember it in the config.

        Args:
            mode: ``dark``, ``light`` or ``system``.
        """
        self.ctx.config.ui_theme = mode
        try:
            self.ctx.save_config()
        except Exception as exc:  # still switch for this run
            log.warning("could not save the theme", extra={"context": {"error": str(exc)}})
        theme.set_mode(mode)
        theme.apply_theme(QApplication.instance())
        log.info("theme changed", extra={"context": {"theme": mode, "palette": theme.ACTIVE}})

    def _on_theme_changed(self, _palette: str = "") -> None:
        """Re-draw the colours that widgets set themselves (status texts, pills, tables)."""
        self.theme_actions[theme.MODE].setChecked(True)
        self.server_controls.refresh()
        for widget in [*self.pages.values(), *(w for p in self.pages.values() for w in p.findChildren(QWidget))]:
            refresh = getattr(type(widget), "refresh", None) or getattr(type(widget), "update_steps", None)
            if refresh is None or not type(widget).__module__.startswith(("app.", "plugins.")):
                continue
            try:
                refresh(widget)
            except TypeError:
                pass  # a refresh() that needs arguments
            except Exception:
                log.exception("restyling after a theme change failed",
                              extra={"context": {"widget": type(widget).__name__}})
        self._refresh_status_dock()
        # Diagnostics lines carry their colour; redraw them so old lines stay readable.
        self.log_console.clear()
        for entry in self._log_entries:
            self._append_log(entry, keep=False)

    def show_about(self) -> None:
        """Show Help > About."""
        AboutDialog(self.profile, self.ctx.config.resolve(self.ctx.config.log_dir), self).exec()

    def _build_status_bar(self) -> None:
        """Add the recording, connection and database indicators to the status bar."""
        self.conn_label = QLabel("")
        self.rec_label = QLabel("")
        db_label = QLabel(f"DB: {self.ctx.db.path.name}")
        db_label.setToolTip(str(self.ctx.db.path))
        workflow = getattr(self.ctx, "workflow", None)  # optional feature
        if workflow is not None:
            workflow.database_changed.connect(
                lambda path: (db_label.setText(f"DB: {Path(path).name}"), db_label.setToolTip(path))
            )
        for w in (self.rec_label, self.conn_label, db_label):
            self.statusBar().addPermanentWidget(w)
        self.statusBar().showMessage("Ready", 3000)

    def _backup_database(self) -> None:
        """Back up the database and report the result."""
        try:
            path = self.ctx.backup_database()
            self.statusBar().showMessage(f"Backup written to {path}", 6000)
        except Exception as exc:
            QMessageBox.critical(self, "Backup", str(exc))

    # -- persistence of window layout -------------------------------------
    def _layout_settings(self) -> QSettings:
        """Return the settings store for the window layout.

        Returns:
            Settings keyed by the profile's organization and application name.
        """
        # defaultFormat() is the native store (the registry on Windows) unless changed, e.g. by
        # the tests, which point it at a temporary INI file.
        return QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope,
                         self.profile.organization, self.profile.app_name)

    def _restore_layout(self) -> None:
        """Restore the saved geometry and dock state, then select the start page.

        The profile's ``start_page`` wins over the last page shown.
        """
        settings = self._layout_settings()
        geometry = settings.value("geometry")
        state = settings.value("windowState")
        if geometry:
            self.restoreGeometry(geometry)
        if state:
            self.restoreState(state)
        else:  # first run: sensible dock sizes once the window has a size
            QTimer.singleShot(0, self._apply_default_dock_sizes)
        visible = settings.value("sidebar/visible", True)
        self.set_sidebar_visible(visible not in (False, "false", "0", 0))
        # The profile's start page wins; otherwise the last page shown, if still visible.
        if not self.show_page(self.profile.start_page) and not self.show_page(str(settings.value("page_key", ""))):
            self.nav.setCurrentRow(0)

    def _apply_default_dock_sizes(self) -> None:
        """Give the docks sensible sizes on first run."""
        self.resizeDocks([self.status_dock], [260], Qt.Orientation.Horizontal)
        self.resizeDocks([self.log_dock], [150], Qt.Orientation.Vertical)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Save the window geometry, dock state and current page before closing.

        Args:
            event: Qt close event.
        """
        settings = self._layout_settings()
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("windowState", self.saveState())
        settings.setValue("page_key", self.current_page_key())
        self._dock_timer.stop()
        super().closeEvent(event)


def _escape_html(text: str) -> str:
    """Escape text for inclusion in HTML.

    Args:
        text: Plain text.

    Returns:
        The text with ``&``, ``<`` and ``>`` escaped.
    """
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
