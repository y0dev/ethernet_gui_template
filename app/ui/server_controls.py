"""Workflow server controls shared by every page: toolbar, Server menu and settings dialog.

The server settings live in the runtime config (``workflow_server_*``) and are
edited in :class:`ServerSettingsDialog` (Server > Configure…), which can also
load and save them as YAML. :class:`ServerControls` owns the actions (Start,
Stop, Configure, Load/Save YAML) and the toolbar at the top of the main
window, so the server can be started from any page.
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from ..context import AppContext
from ..core.config import PROJECT_ROOT
from ..core.models import Transport
from ..core.server_settings import (
    ServerSettings,
    ServerSettingsError,
    load_server_settings,
    save_server_settings,
)
from ..core.services import WorkflowError
from .dialogs.editors import FramingEditor
from .styles import theme
from .widgets.common import show_error

log = logging.getLogger(__name__)

YAML_FILTER = "Server settings (*.yaml *.yml);;All files (*)"
TRANSPORT_NAMES = {"tcp_server": "TCP server", "udp_server": "UDP server"}


def local_ipv4_addresses() -> list[str]:
    """List this computer's non-loopback IPv4 addresses.

    Returns:
        The addresses, sorted and without duplicates.
    """
    addresses = []
    for address in QNetworkInterface.allAddresses():
        if address.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol and not address.isLoopback():
            addresses.append(address.toString())
    return sorted(set(addresses))


def describe(settings: ServerSettings) -> str:
    """One-line summary, e.g. ``TCP server · 0.0.0.0:5000 · delimiter 0a``.

    Args:
        settings: Server settings.

    Returns:
        The summary.
    """
    framing = settings.framing.get("type", "raw")
    if settings.transport == "udp_server":
        framing = "datagrams"
    elif framing == "delimiter":
        framing = f"delimiter {settings.framing.get('delimiter_hex', '')}"
    return f"{TRANSPORT_NAMES.get(settings.transport, settings.transport)} · " \
           f"{settings.host}:{settings.port} · {framing}"


class ServerSettingsDialog(QDialog):
    """Edit the workflow server settings; load or save them as YAML."""

    def __init__(self, settings: ServerSettings, parent: QWidget | None = None) -> None:
        """Build the form, filled with ``settings``.

        Args:
            settings: Settings to start from.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.setWindowTitle("Server configuration")
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.transport = QComboBox()
        for value, label in TRANSPORT_NAMES.items():
            self.transport.addItem(label, value)
        self.host = QComboBox()
        # Editable: pick 0.0.0.0, loopback or one of this computer's addresses, or type any other.
        self.host.setEditable(True)
        self.host.addItem("0.0.0.0")
        self.host.setItemData(0, "All network interfaces", Qt.ItemDataRole.ToolTipRole)
        self.host.addItem("127.0.0.1")
        for address in local_ipv4_addresses():
            self.host.addItem(address)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.framing = FramingEditor(settings.framing)
        form.addRow("Transport", self.transport)
        form.addRow("Bind IP address", self.host)
        form.addRow("Port", self.port)
        form.addRow("Message framing (TCP)", self.framing)
        layout.addLayout(form)
        hint = QLabel("0.0.0.0 accepts devices on every network interface; 127.0.0.1 only on this computer. "
                      "Framing says where one message ends in the TCP stream (e.g. Delimiter 0a for "
                      "newline-terminated messages).")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.load_button = QPushButton("Load YAML…")
        self.save_button = QPushButton("Save as YAML…")
        buttons.addButton(self.load_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.save_button, QDialogButtonBox.ButtonRole.ActionRole)
        self.load_button.clicked.connect(self._load_yaml)
        self.save_button.clicked.connect(self._save_yaml)
        buttons.accepted.connect(self._validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.transport.currentIndexChanged.connect(self._on_transport_changed)
        self.set_settings(settings)
        self.result_settings = settings

    def set_settings(self, settings: ServerSettings) -> None:
        """Show other settings in the form.

        Args:
            settings: Settings to show.
        """
        self.transport.setCurrentIndex(max(0, self.transport.findData(settings.transport)))
        self.host.setEditText(settings.host)
        self.port.setValue(settings.port)
        self.framing.set_framing(settings.framing)
        self._on_transport_changed()

    def settings(self) -> ServerSettings:
        """Return the settings entered.

        Returns:
            The settings (not yet validated).
        """
        return ServerSettings(self.transport.currentData(), self.host.currentText().strip() or "0.0.0.0",
                              self.port.value(), self.framing.framing_config())

    def _on_transport_changed(self) -> None:
        """Enable the framing editor only for a TCP server."""
        self.framing.setEnabled(self.transport.currentData() == "tcp_server")

    def _load_yaml(self) -> None:
        """Fill the form from a YAML file."""
        path, _ = QFileDialog.getOpenFileName(self, "Load server settings", str(PROJECT_ROOT), YAML_FILTER)
        if path:
            try:
                self.set_settings(load_server_settings(path))
            except ServerSettingsError as exc:
                show_error(self, "Load server settings", exc)

    def _save_yaml(self) -> None:
        """Write the form to a YAML file."""
        path, _ = QFileDialog.getSaveFileName(self, "Save server settings", str(PROJECT_ROOT / "server.yaml"),
                                              YAML_FILTER)
        if path:
            try:
                save_server_settings(self.settings(), path)
            except (ServerSettingsError, OSError) as exc:
                show_error(self, "Save server settings", exc)

    def _validate_and_accept(self) -> None:
        """Accept only valid settings."""
        settings = self.settings()
        try:
            settings.validate()
        except ServerSettingsError as exc:
            show_error(self, "Server configuration", exc)
            return
        self.result_settings = settings
        self.accept()


class ServerControls(QObject):
    """Start / stop / configure the workflow server from a toolbar and a menu."""

    def __init__(self, ctx: AppContext, window: QWidget) -> None:
        """Create the actions and follow the server state.

        Args:
            ctx: Application context.
            window: Parent for dialogs (the main window).
        """
        super().__init__(window)
        self.ctx = ctx
        self.wf = ctx.workflow
        self.window = window
        self.start_action = QAction("Start server", self)
        self.start_action.setToolTip("Start (or restart) the workflow server with the configured settings")
        self.start_action.triggered.connect(lambda: self.start())
        self.stop_action = QAction("Stop server", self)
        self.stop_action.triggered.connect(lambda: self.stop())
        self.configure_action = QAction("Configure server…", self)
        self.configure_action.triggered.connect(lambda: self.configure())
        self.load_action = QAction("Load settings from YAML…", self)
        self.load_action.triggered.connect(lambda: self.load_yaml())
        self.save_action = QAction("Save settings as YAML…", self)
        self.save_action.triggered.connect(lambda: self.save_yaml())
        self.wf.server_state_changed.connect(lambda _s: self.refresh())
        self.wf.session_changed.connect(lambda _s: self.refresh())
        self.toolbar: QToolBar | None = None
        self.bars: list[ServerBar] = []
        self.refresh()

    # -- settings -------------------------------------------------------------
    @property
    def settings(self) -> ServerSettings:
        """The configured server settings."""
        return ServerSettings.from_config(self.ctx.config)

    def apply(self, settings: ServerSettings) -> None:
        """Store new settings, save the config and offer to restart a running server.

        Args:
            settings: New settings.

        Raises:
            ServerSettingsError: If the settings are invalid.
        """
        settings.apply_to(self.ctx.config)
        try:
            self.ctx.save_config()
        except Exception as exc:  # the settings still apply to this run
            log.warning("could not save configuration", extra={"context": {"error": str(exc)}})
        log.info("server settings changed", extra={"context": {"settings": describe(settings)}})
        # Every server bar (toolbar, workflow step 1, …) follows server_state_changed, so
        # re-announcing the unchanged state makes them all show the new settings.
        self.wf.server_state_changed.emit(self.wf.server_state.value)
        self.refresh()
        if self.wf.server_running and QMessageBox.question(
            self.window, "Server configuration", "The server is running. Restart it now with the new settings?"
        ) == QMessageBox.StandardButton.Yes:
            self.start(confirm=False)

    def configure(self) -> bool:
        """Open the settings dialog and apply the result.

        Returns:
            True if new settings were applied.
        """
        dialog = ServerSettingsDialog(self.settings, self.window)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return False
        self.apply(dialog.result_settings)
        return True

    def load_yaml(self, path: str | Path | None = None) -> bool:
        """Apply settings from a YAML file, asking for one if ``path`` is None.

        Args:
            path: File to read.

        Returns:
            True if settings were applied.
        """
        if path is None:
            path, _ = QFileDialog.getOpenFileName(self.window, "Load server settings", str(PROJECT_ROOT),
                                                  YAML_FILTER)
            if not path:
                return False
        try:
            self.apply(load_server_settings(path))
        except ServerSettingsError as exc:
            show_error(self.window, "Load server settings", exc)
            return False
        log.info("server settings loaded", extra={"context": {"path": str(path)}})
        return True

    def save_yaml(self, path: str | Path | None = None) -> bool:
        """Write the configured settings to a YAML file, asking where if ``path`` is None.

        Args:
            path: Destination file.

        Returns:
            True if the file was written.
        """
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self.window, "Save server settings",
                                                  str(PROJECT_ROOT / "server.yaml"), YAML_FILTER)
            if not path:
                return False
        try:
            save_server_settings(self.settings, path)
        except (ServerSettingsError, OSError) as exc:
            show_error(self.window, "Save server settings", exc)
            return False
        return True

    # -- start / stop -----------------------------------------------------------
    def _confirm_drop_session(self, title: str) -> bool:
        """Ask before an action that disconnects devices while a session records."""
        return self.wf.session_id is None or QMessageBox.question(
            self.window, title, "A session is recording. Continue anyway? Devices will be disconnected."
        ) == QMessageBox.StandardButton.Yes

    def start(self, confirm: bool = True) -> bool:
        """Start, or restart, the workflow server with the configured settings.

        Args:
            confirm: Ask first when a restart would interrupt a recording session.

        Returns:
            True if the server is listening afterwards.
        """
        if confirm and self.wf.server_running and not self._confirm_drop_session("Restart server"):
            return False
        s = self.settings
        try:
            self.wf.start_server(s.host, s.port, Transport(s.transport), s.framing)
        except (WorkflowError, ValueError) as exc:
            show_error(self.window, "Start server", exc)
        self.refresh()
        return self.wf.server_running

    def stop(self, confirm: bool = True) -> None:
        """Stop the workflow server.

        Args:
            confirm: Ask first while a session is recording.
        """
        if confirm and not self._confirm_drop_session("Stop server"):
            return
        self.wf.stop_server()
        self.refresh()

    # -- toolbar ----------------------------------------------------------------
    def build_toolbar(self) -> QToolBar:
        """Create the toolbar at the top of the main window, holding one :class:`ServerBar`.

        Returns:
            The toolbar (add it to the main window's top area).
        """
        toolbar = QToolBar("Server")
        toolbar.setObjectName("ServerToolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        self.bar = ServerBar(self)
        toolbar.addWidget(self.bar)
        self.toolbar = toolbar
        return toolbar

    def refresh(self) -> None:
        """Update the actions and every server bar to the server state."""
        running = self.wf.server_running
        self.start_action.setText("Restart server" if running else "Start server")
        self.stop_action.setEnabled(running)
        for bar in self.bars:
            bar.refresh()


def connect_addresses(address: str) -> str:
    """Addresses devices should connect to for a server bound to ``address``.

    Args:
        address: ``host:port`` the server is bound to.

    Returns:
        ``ip:port`` entries separated by commas (every local IPv4 address for 0.0.0.0).
    """
    host, _, port = address.rpartition(":")
    targets = local_ipv4_addresses() if host in ("0.0.0.0", "::", "") else [host]
    return ", ".join(f"{t}:{port}" for t in targets) or address


class ServerBar(QFrame):
    """One row of server controls: status pill, settings, where to connect, Configure, Start/Stop.

    Used in the toolbar at the top of the main window and in step 1 of the
    Session Workflow; every bar follows the same :class:`ServerControls`.
    """

    def __init__(self, controls: ServerControls, parent: QWidget | None = None) -> None:
        """Build the bar and register it with ``controls``.

        Args:
            controls: Shared server controls.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.controls = controls
        self.setObjectName("ServerBar")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        row.setSpacing(10)
        title = QLabel("SERVER")
        title.setObjectName("SectionTitle")
        self.pill = QLabel("")
        self.pill.setObjectName("StatePill")
        self.pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.pill.setMinimumWidth(104)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.summary = QLabel("")
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.hint = QLabel("")
        self.hint.setObjectName("Dim")
        self.hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        text.addWidget(self.summary)
        text.addWidget(self.hint)
        self.configure_button = QPushButton("Configure…")
        self.configure_button.setToolTip("Transport, bind address, port and framing (also Server > Configure…)")
        self.configure_button.clicked.connect(lambda: controls.configure())
        self.toggle_button = QPushButton("")
        self.toggle_button.setMinimumWidth(130)
        self.toggle_button.clicked.connect(self.toggle)
        row.addWidget(title)
        row.addWidget(self.pill)
        row.addLayout(text, 1)
        row.addWidget(self.configure_button)
        row.addWidget(self.toggle_button)
        controls.bars.append(self)
        self.destroyed.connect(lambda _o=None, bars=controls.bars: bars.remove(self) if self in bars else None)
        self.refresh()

    def toggle(self) -> None:
        """Start the server when it is stopped, stop it when it runs."""
        if self.controls.wf.server_running:
            self.controls.stop()
        else:
            self.controls.start()

    def refresh(self) -> None:
        """Show the server state, its settings and the button for the next action."""
        wf = self.controls.wf
        running = wf.server_running
        state = wf.server_state.value
        color = QColor(theme.STATE_COLORS.get(state, theme.TEXT_DIM))
        self.pill.setText(f"● {state}")
        self.pill.setStyleSheet(
            f"QLabel#StatePill {{ color: {color.name()}; border: 1px solid {color.name()}; border-radius: 10px;"
            f" padding: 2px 10px; font-weight: 600;"
            f" background: rgba({color.red()}, {color.green()}, {color.blue()}, 38); }}")
        self.summary.setText(describe(self.controls.settings))
        if running:
            self.hint.setText(f"Devices connect to {connect_addresses(wf.server_address())}")
            self.toggle_button.setText("■  Stop server")
            self.toggle_button.setObjectName("Danger")
        else:
            self.hint.setText("Stopped. Press Start server so devices can connect.")
            self.toggle_button.setText("▶  Start server")
            self.toggle_button.setObjectName("Primary")
        # The object name picks the style (Primary / Danger); re-polish so the change shows.
        self.toggle_button.style().unpolish(self.toggle_button)
        self.toggle_button.style().polish(self.toggle_button)
        self.configure_button.setEnabled(True)
