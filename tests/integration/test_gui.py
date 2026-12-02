"""GUI startup and page wiring (offscreen)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtCore import Qt

from app.context import AppContext
from app.core.config import AppConfig
from app.core.models import ConnectionConfig, Device, Direction, Packet, Transport
from app.ui.main_window import MainWindow
from app.ui.registry import BUILTIN_PAGES


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    """Provide a shown main window over a fresh database and isolated settings.

    Args:
        qtbot: pytest-qt robot fixture.
        tmp_path: pytest temporary directory.
        monkeypatch: pytest monkeypatch fixture.

    Yields:
        The main window; it and its services are shut down afterwards.
    """
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))  # isolate QSettings
    config = AppConfig(
        database_path=str(tmp_path / "gui.db"), backup_dir=str(tmp_path / "bk"),
        log_dir=str(tmp_path / "logs"),
    )
    from PySide6.QtCore import QCoreApplication, QEvent, QObject

    owner = QObject()
    ctx = AppContext.create(config, tmp_path / "config.json", owner)
    win = MainWindow(ctx)
    qtbot.addWidget(win)
    win.show()
    yield win
    win.close()
    ctx.shutdown()
    qtbot.wait(20)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def page_or_skip(window, key: str):
    """Return the page for a key, skipping the test if the project removed it.

    Args:
        window: Main window.
        key: Page key.

    Returns:
        The page widget.
    """
    page = window.pages_by_key.get(key)
    if page is None:
        pytest.skip(f"page '{key}' is not part of this project")
    return page


def show_page(window, key: str) -> None:
    """Select a page in the navigation.

    Args:
        window: Main window.
        key: Page key; the test is skipped if the page does not exist.
    """
    page = page_or_skip(window, key)
    window.nav.setCurrentRow(window.stack.indexOf(page))


def test_every_page_opens(qtbot, window):
    """Every built-in page is listed and can be selected.

    Args:
        qtbot: pytest-qt robot fixture.
        window: Main window.
    """
    assert window.nav.count() == len(BUILTIN_PAGES)
    for row in range(window.nav.count()):
        window.nav.setCurrentRow(row)
        qtbot.wait(10)
        assert window.stack.currentIndex() == row


def test_pages_reflect_services(qtbot, window):
    """Pages show service data, and the packet monitor's hex and direction filters work.

    Args:
        qtbot: pytest-qt robot fixture.
        window: Main window.
    """
    ctx = window.ctx
    ctx.devices.save(Device("dev-a", "127.0.0.1", 1234))
    ctx.connections.save_config(ConnectionConfig("c-a", Transport.UDP_SERVER, "127.0.0.1"))
    show_page(window, "devices")
    assert page_or_skip(window, "devices").model.rowCount() == 1
    show_page(window, "connections")
    assert page_or_skip(window, "connections").model.rowCount() == 1

    monitor = page_or_skip(window, "packet_monitor")
    ctx.capture.add_packet(Packet(0.0, Direction.RX, "a", "b", b"\xAA\x55hello"))
    ctx.capture.add_packet(Packet(0.0, Direction.TX, "b", "a", b"\x01\x02"))
    qtbot.waitUntil(lambda: monitor.model.rowCount() == 2, timeout=2000)
    monitor.search.setText("aa 55")
    assert monitor.proxy.rowCount() == 1
    monitor.search.setText("")
    monitor.direction.setCurrentIndex(2)  # TX only
    assert monitor.proxy.rowCount() == 1


def test_porting_page_lists_modules(qtbot, window):
    """The porting page lists a project's modules and shows the selected one.

    Args:
        qtbot: pytest-qt robot fixture.
        window: Main window.
    """
    porting = window.ctx.porting
    pid = porting.create_project("fw")
    porting.add_module(pid, "src/a.c")
    page = page_or_skip(window, "porting")
    page.reload_projects(pid)
    assert page.modules_model.rowCount() == 1
    page.modules_view.selectRow(0)
    page.modules_view.setCurrentIndex(page.modules_model.index(0, 0))
    assert page.detail_title.text() == "a"
    assert "no verification" in page.verify_hint.text()
    assert page.modules_model.index(0, 2).data() == "Not Analyzed"


def test_connection_dialog_returns_enum(qtbot):
    """The connection dialog stores a ``Transport`` enum and raw framing for UDP.

    Args:
        qtbot: pytest-qt robot fixture.
    """
    from app.ui.dialogs.editors import ConnectionDialog

    dialog = ConnectionDialog(None, [], [])
    qtbot.addWidget(dialog)
    dialog.name.setText("x")
    dialog.transport.setCurrentIndex(3)  # UDP server
    dialog._validate_and_accept()
    assert dialog.config.transport is Transport.UDP_SERVER
    assert dialog.config.framing == {"type": "raw"}


def test_runner_executes_pytest_subprocess(qtbot, db):
    """The Test Bench path runs pytest in a QProcess, parses JUnit and stores results.

    Args:
        qtbot: pytest-qt robot fixture.
        db: Migrated test database.
    """
    from app.core.services import ConnectionManager, TestRunner

    runner = TestRunner(db, ConnectionManager(db))
    with qtbot.waitSignal(runner.suite_finished, timeout=60000) as done:
        runner.run_pytest("tests/unit/test_database.py::test_migrate_is_idempotent", ["-p", "no:cacheprovider"])
    summary = done.args[0]
    assert (summary.passed, summary.failed, summary.exit_code) == (1, 0, 0)
    assert runner.results.recent()[0]["status"] == "passed"


def test_window_follows_project_profile(qtbot, tmp_path, monkeypatch):
    """The window follows the project profile: title, page order, start page, plugins and SQL folders.

    Args:
        qtbot: pytest-qt robot fixture.
        tmp_path: pytest temporary directory.
        monkeypatch: pytest monkeypatch fixture.
    """
    from PySide6.QtCore import QCoreApplication, QEvent, QObject

    from app.project import ProjectProfile
    from app.ui.registry import PageRegistry

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    profile = ProjectProfile(app_name="Acme Bench", pages=["database", "settings"], start_page="settings",
                             plugins=["plugins.example_queries"])
    registry = PageRegistry()
    assert registry.load_plugins(profile.plugins) == []
    pages, warnings = registry.select(profile.pages)
    assert warnings == []
    owner = QObject()
    ctx = AppContext.create(AppConfig(database_path=str(tmp_path / "p.db"), log_dir=str(tmp_path / "l")),
                            tmp_path / "c.json", owner, sql_dirs=profile.sql_paths())
    win = MainWindow(ctx, pages, profile)
    qtbot.addWidget(win)
    try:
        assert win.windowTitle() == "Acme Bench"
        assert [win.nav.item(i).text() for i in range(win.nav.count())] == [
            "1  Database Explorer", "2  Settings", "3  My Queries"]
        assert win.nav.currentRow() == 1                     # start_page
        explorer = win.pages_by_key["database"].queries
        explorer.reload_list()
        item = explorer.list.findItems("example.operation_pass_rate", Qt.MatchFlag.MatchExactly)[0]
        explorer.list.setCurrentItem(item)
        assert 'ctx.db.run("example.operation_pass_rate")' == explorer.python_call.text()
        explorer.run_query()
        assert explorer.model.headers == ["operation_name", "runs", "passed", "pass_percent"]
        explorer.editor.setPlainText("SELECT name FROM sqlite_master WHERE type = :kind")
        assert list(explorer._param_edits) == ["kind"]
        explorer._param_edits["kind"].setText("table")
        explorer.run_query()
        assert explorer.model.rowCount() > 10
        win.pages_by_key["example_queries"].run_selected_query()
    finally:
        win.close()
        ctx.shutdown()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _make_project_db(path: Path) -> None:
    """Create an SQLite file the workbench did not create, with one table.

    Args:
        path: File to create.
    """
    import sqlite3

    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE readings (id INTEGER PRIMARY KEY, sensor TEXT NOT NULL UNIQUE, "
                     "value REAL, note TEXT)")
        conn.execute("INSERT INTO readings (sensor, value) VALUES ('t1', 1.5), ('t2', 2.5)")


def test_table_editor_edits_and_saves(qtbot, tmp_path):
    """Cell edits, new rows and deletions are saved together; bad input and conflicts are reported.

    Args:
        qtbot: pytest-qt robot fixture.
        tmp_path: pytest temporary directory.
    """
    from app.core.database import Database
    from app.ui.widgets.table_editor import TableEditor

    _make_project_db(tmp_path / "plant.db")
    db = Database(tmp_path / "plant.db", wal=False)
    try:
        editor = TableEditor(db, "readings")
        qtbot.addWidget(editor)
        model = editor.model
        assert model.rowCount() == 2 and not editor.chooser.isVisible()
        assert not editor.buttons["save"].isEnabled()

        assert model.setData(model.index(0, 3), "checked")
        assert not model.setData(model.index(0, 2), "warm")          # REAL column
        assert "expects a number" in editor.status.text()
        new_row = model.add_row()
        assert model.index(new_row, 3).data() == "NULL"
        assert model.setData(model.index(new_row, 1), "t3")
        model.toggle_deleted([1])
        assert editor.buttons["save"].isEnabled() and "1 edited, 1 new, 1 to delete" in editor.status.text()
        assert editor.save_changes() == 3
        assert [r.values[1] for r in model.rows] == ["t1", "t3"] and model.rows[0].values[3] == "checked"
        assert not model.has_changes()

        model.setData(model.index(1, 1), "t1")                       # violates UNIQUE
        assert editor.save_changes() == 0 and "Not saved" in editor.status.text()
        assert model.has_changes()                                   # kept for fixing
        editor.revert_changes()
        assert not model.has_changes() and model.rows[1].values[1] == "t3"

        viewer = TableEditor(db, "readings", read_only=True)
        qtbot.addWidget(viewer)
        assert not viewer.buttons["save"].isVisibleTo(viewer)
        assert not viewer.model.setData(viewer.model.index(0, 3), "x")
    finally:
        db.close()


def test_explorer_hides_workbench_tables_and_opens_files(qtbot, window, tmp_path):
    """The explorer lists only project tables by default and browses other files without changing them.

    Args:
        qtbot: pytest-qt robot fixture.
        window: Main window.
        tmp_path: pytest temporary directory.
    """
    import sqlite3

    explorer = page_or_skip(window, "database")
    window.ctx.db.execute("CREATE TABLE calibration (id INTEGER PRIMARY KEY, value REAL)")
    explorer.reload_tables()
    chooser = explorer.browser.chooser
    assert [chooser.itemText(i) for i in range(chooser.count())] == ["calibration"]
    explorer.browser.show_workbench.setChecked(True)
    names = [chooser.itemText(i) for i in range(chooser.count())]
    assert "sessions" in names and "calibration" in names

    project = tmp_path / "plant.db"
    _make_project_db(project)
    explorer.open_file(str(project))
    chooser = explorer.browser.chooser
    assert [chooser.itemText(i) for i in range(chooser.count())] == ["readings"]
    assert explorer.browser.model.rowCount() == 2 and explorer.browser.read_only
    assert "not modified" in explorer.source_label.text()
    explorer.use_workbench_database()
    with sqlite3.connect(project) as conn:                           # the file kept only its own table
        assert [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")] == ["readings"]
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"


# -- sidebar, server toolbar, About -------------------------------------------
@pytest.fixture
def make_window(qtbot, tmp_path, monkeypatch):
    """Build main windows sharing one isolated settings store (unique organization name).

    Yields:
        ``make()`` returning a new, shown main window over the same context.
    """
    import uuid

    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings

    from app.project import ProjectProfile

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    profile = ProjectProfile(organization=f"ewb-test-{uuid.uuid4().hex[:8]}", app_name="Sidebar Test",
                             version="2.3.4", description="Test bench.", developer="QA Team")
    owner = QObject()
    ctx = AppContext.create(AppConfig(database_path=str(tmp_path / "w.db"), log_dir=str(tmp_path / "logs")),
                            tmp_path / "config.json", owner)
    windows = []

    def make():
        win = MainWindow(ctx, None, profile)
        qtbot.addWidget(win)
        win.show()
        windows.append(win)
        return win

    yield make
    for win in windows:
        win.close()
    ctx.shutdown()
    QSettings(QSettings.defaultFormat(), QSettings.Scope.UserScope, profile.organization, profile.app_name).clear()
    qtbot.wait(20)
    owner.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _nav_titles(win):
    return [win.nav.item(i).text() for i in range(win.nav.count())]


def test_sidebar_toggle_is_remembered(make_window):
    """View > Sidebar > Show sidebar hides the sidebar, and the next window starts that way."""
    win = make_window()
    assert win.sidebar.isVisible()
    win.sidebar_action.trigger()
    assert not win.sidebar.isVisible()
    win.close()
    again = make_window()
    assert not again.sidebar.isVisible() and not again.sidebar_action.isChecked()
    again.sidebar_action.trigger()
    assert again.sidebar.isVisible()


def test_arrange_pages_orders_and_hides(make_window):
    """Arranging reorders the sidebar and View menu, hides pages, and is remembered."""
    win = make_window()
    keys = win.default_order
    assert win.view_menu.actions()[0].text() == win.page_specs[0].title
    win.show_page("logs")
    order = [keys[-1], *keys[:-1]]                       # last page first
    win.set_navigation(order, {keys[1]})
    visible = [k for k in order if k != keys[1]]
    assert win.visible_page_keys() == visible
    assert win.nav.count() == len(keys) - 1
    assert _nav_titles(win)[0].endswith(win.page_specs[-1].title)
    assert win.current_page_key() == "logs"              # still on the same page
    win.nav.setCurrentRow(0)
    assert win.stack.currentWidget() is win.pages_by_key[keys[-1]]
    pages_in_menu = [a.text() for a in win.page_actions]
    assert len(pages_in_menu) == len(visible) and win.page_actions[0].shortcut().toString() == "Ctrl+1"
    assert not win.show_page(keys[1])                    # hidden pages cannot be shown
    win.close()
    assert make_window().visible_page_keys() == visible
    win.set_navigation(keys, set(keys))                  # hiding everything is refused
    assert win.hidden_pages == set()


def test_arrange_dialog(qtbot):
    """The dialog moves pages, untick hides them, and at least one must stay visible."""
    from PySide6.QtCore import Qt

    from app.ui.dialogs.arrange_pages import ArrangePagesDialog

    pages = [("a", "Alpha"), ("b", "Beta"), ("c", "Gamma")]
    dialog = ArrangePagesDialog(pages, ["b", "a", "c"], {"c"}, ["a", "b", "c"])
    qtbot.addWidget(dialog)
    assert dialog.order() == ["b", "a", "c"] and dialog.hidden() == {"c"}
    dialog.list.setCurrentRow(2)
    dialog.move(-1)
    assert dialog.order() == ["b", "c", "a"]
    for i in range(3):
        dialog.list.item(i).setCheckState(Qt.CheckState.Unchecked)
    dialog._validate_and_accept()
    assert dialog.result() == 0 and "at least one" in dialog.error.text()
    dialog.reset_button.click()
    assert dialog.order() == ["a", "b", "c"] and dialog.hidden() == set()


def test_server_toolbar_starts_and_stops(qtbot, make_window, monkeypatch):
    """The toolbar starts the configured server from any page and shows where devices connect."""
    import socket

    from PySide6.QtWidgets import QMessageBox

    from app.core.server_settings import ServerSettings

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    win = make_window()
    controls = win.server_controls
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    controls.apply(ServerSettings("tcp_server", "127.0.0.1", port, {"type": "raw"}))
    bar = controls.bar
    assert f"127.0.0.1:{port}" in bar.summary.text()
    assert "Start server" in bar.toggle_button.text() and bar.toggle_button.objectName() == "Primary"
    assert bar.pill.text() == "● Disconnected"
    win.show_page("logs")
    bar.toggle_button.click()
    assert win.ctx.workflow.server_running
    assert bar.pill.text() == "● Listening" and f"127.0.0.1:{port}" in bar.hint.text()
    assert "Stop server" in bar.toggle_button.text() and bar.toggle_button.objectName() == "Danger"
    assert controls.stop_action.isEnabled() and controls.start_action.text() == "Restart server"
    # step 1 of the workflow shows the details and where to connect, without a second Start button
    step = win.pages_by_key["workflow"].server_step
    assert not hasattr(step, "bar") and step.fields["port"].text() == str(port)
    assert "Listening" in step.connect_hint.text()
    bar.toggle_button.click()
    assert not win.ctx.workflow.server_running
    assert "Start server" in step.connect_hint.text()
    assert bar.pill.text() == "● Disconnected" and "Start server" in bar.toggle_button.text()


def test_server_dialog_and_yaml_actions(qtbot, make_window, tmp_path, monkeypatch):
    """The dialog validates its form; the Server menu saves and loads YAML."""
    from PySide6.QtWidgets import QMessageBox

    from app.core.server_settings import ServerSettings
    from app.ui.server_controls import ServerSettingsDialog

    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **k: errors.append(a[2]))
    dialog = ServerSettingsDialog(ServerSettings())
    qtbot.addWidget(dialog)
    dialog.port.setValue(6100)
    dialog.framing.kind.setCurrentIndex(dialog.framing.kind.findData("delimiter"))
    dialog.framing.delimiter.setText("zz")
    dialog._validate_and_accept()
    assert errors and dialog.result() == 0
    dialog.framing.delimiter.setText("0a")
    dialog._validate_and_accept()
    assert dialog.result_settings.port == 6100 and dialog.result_settings.framing["delimiter_hex"] == "0a"
    dialog.transport.setCurrentIndex(dialog.transport.findData("udp_server"))
    assert not dialog.framing.isEnabled()

    win = make_window()
    path = tmp_path / "server.yaml"
    win.server_controls.apply(ServerSettings("udp_server", "127.0.0.1", 6200))
    assert win.server_controls.save_yaml(path)
    win.server_controls.apply(ServerSettings())
    assert win.server_controls.load_yaml(path)
    assert (win.ctx.config.workflow_server_transport, win.ctx.config.workflow_server_port) == ("udp_server", 6200)
    assert "UDP server" in win.server_controls.bar.summary.text()
    # settings changed through step 1's own controls show in the toolbar too, and the other way round
    step = win.pages_by_key["workflow"].server_step
    step.controls.apply(ServerSettings("tcp_server", "127.0.0.1", 6300))
    assert "127.0.0.1:6300" in win.server_controls.bar.summary.text()
    win.server_controls.apply(ServerSettings("tcp_server", "127.0.0.1", 6400))
    assert step.fields["port"].text() == "6400" and step.fields["host"].text() == "127.0.0.1"


def test_help_how_to_opens_every_guide(qtbot, make_window):
    """Help > How to lists the guides, and each one exists and opens in the reader."""
    from app.ui.dialogs.how_to import GUIDES_DIR, guide_entries

    win = make_window()
    titles = [a.text() for a in win.how_to_menu.actions() if not a.isSeparator()]
    assert titles == [t for t, _ in guide_entries()] and "Add DLL functions to the Operations Menu" in titles
    for _title, name in guide_entries():
        assert (GUIDES_DIR / name).is_file(), name
    win.how_to_menu.actions()[0].trigger()
    reader = win.how_to_dialog
    assert reader.isVisible() and reader.list.currentItem().text() == titles[0]
    assert "DLL" in reader.browser.toPlainText()
    reader.list.setCurrentRow(len(titles) - 1)                      # All guides
    assert "Guides: making the workbench yours" in reader.browser.toPlainText()
    assert win.show_how_to("dll-hooks.md") is reader                 # one reader, raised again
    assert not reader.show_guide("no-such-guide.md") and "not found" in reader.browser.toPlainText()


def test_database_step_waits_for_server(qtbot, make_window, tmp_path):
    """Step 2's buttons stay disabled, and the service refuses, until the server runs."""
    import socket

    from app.core.server_settings import ServerSettings
    from app.core.services import WorkflowError

    win = make_window()
    wf = win.ctx.workflow
    step = win.pages_by_key["workflow"].database_step
    assert not any(b.isEnabled() for b in step.db_buttons) and "Start the server" in step.status.text()
    with pytest.raises(WorkflowError, match="start the server"):
        wf.use_current_database()
    with pytest.raises(WorkflowError, match="start the server"):
        wf.open_database(tmp_path / "x.db")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    ServerSettings("tcp_server", "127.0.0.1", port).apply_to(win.ctx.config)
    assert win.server_controls.start()
    assert all(b.isEnabled() for b in step.db_buttons) and "Confirm a database" in step.status.text()
    step.use_current_database()
    assert wf.database_confirmed


def test_about_dialog(qtbot, make_window, monkeypatch):
    """Help > About shows the profile, runtime versions and log folder, and opens the folder."""
    import platform

    import PySide6
    from PySide6.QtGui import QDesktopServices

    from app.ui.dialogs.about import AboutDialog

    win = make_window()
    log_dir = win.ctx.config.resolve(win.ctx.config.log_dir)
    dialog = AboutDialog(win.profile, log_dir)
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "About Sidebar Test"
    assert dialog.version_label.text() == "Version 2.3.4" and dialog.description_label.text() == "Test bench."
    assert dialog.values["Developer"].text() == "QA Team"
    assert dialog.values["Python"].text() == platform.python_version()
    assert dialog.values["Qt (PySide6)"].text() == PySide6.__version__
    assert dialog.values["Log files"].text() == str(log_dir)
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    assert dialog.open_log_folder() and Path(opened[0]) == log_dir
    dialog.close_button.click()
    assert dialog.result() == 1

def test_theme_switch_dark_light_system(qtbot, make_window, monkeypatch):
    """View > Theme switches palettes live, saves the choice, and System follows the OS setting."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from app.ui.styles import theme

    win = make_window()
    settings_page = win.pages_by_key["settings"]
    assert theme.MODE == "dark" and win.theme_actions["dark"].isChecked()
    win.theme_actions["light"].trigger()
    assert theme.ACTIVE == "light" and theme.BG == theme.PALETTES["light"]["BG"]
    assert win.ctx.config.ui_theme == "light" and win.theme_actions["light"].isChecked()
    assert theme.PALETTES["light"]["BG"] in QGuiApplication.instance().styleSheet()
    assert settings_page.editors["ui_theme"].currentData() == "light"          # Settings box follows
    assert theme.STATE_COLORS["Listening"] == theme.PALETTES["light"]["OK"]
    # live maps and inline colours follow too
    from app.ui.pages.workflow import RESULT_COLORS
    assert RESULT_COLORS["passed"] == theme.PALETTES["light"]["OK"]
    assert theme.PALETTES["light"]["TEXT_DIM"] in win.server_controls.bar.pill.styleSheet().lower() or \
        theme.STATE_COLORS["Disconnected"].lower() in win.server_controls.bar.pill.styleSheet().lower()

    hints = QGuiApplication.styleHints()
    monkeypatch.setattr(type(hints), "colorScheme", lambda self: Qt.ColorScheme.Light)
    win.theme_actions["system"].trigger()
    assert theme.MODE == "system" and theme.ACTIVE == "light"
    monkeypatch.setattr(type(hints), "colorScheme", lambda self: Qt.ColorScheme.Dark)
    assert theme.effective_mode() == "dark"
    win.theme_actions["dark"].trigger()
    assert theme.ACTIVE == "dark" and win.ctx.config.ui_theme == "dark"


def test_theme_setting_is_validated():
    """Only dark, light and system are accepted in the config."""
    from app.core.config import AppConfig, ConfigError

    with pytest.raises(ConfigError, match="ui_theme"):
        AppConfig(ui_theme="purple").validate()
    from app.ui.styles import theme
    with pytest.raises(ValueError):
        theme.set_mode("purple")