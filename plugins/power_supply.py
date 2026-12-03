"""Power Supply page (plugin): control a Keysight E3632A over RS-232.

The instrument is driven by :class:`app.core.instruments.KeysightE3632A_RS232`
(plain Python, usable from scripts and tests too). Every call runs on one
worker thread, in order, so a slow or missing reply never freezes the window.

Enable it in ``project.json``: ``"plugins.power_supply"`` in ``plugins`` and
``"power_supply"`` in ``pages``.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.instruments.keysight_e3632a import BAUD_RATES, PARITIES, RANGES, KeysightE3632A_RS232, available_ports
from app.ui.styles import theme
from app.ui.widgets.common import HexView, PageHeader, StatCard


class _Bridge(QObject):
    """Carries a finished worker call back to the GUI thread."""

    done = Signal(object, object, object)  # callback, result, error


class PowerSupplyPage(QWidget):
    def __init__(self, ctx, parent: QWidget | None = None) -> None:
        """Build the connection bar, readouts, settings, output, protection and SCPI controls.

        Args:
            ctx: Application context with every service.
            parent: Optional parent widget.
        """
        super().__init__(parent)
        self.ctx = ctx
        self.psu: KeysightE3632A_RS232 | None = None
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="e3632a")
        self._bridge = _Bridge(self)
        self._bridge.done.connect(self._finished)
        self._polling = False
        self._monitor = QTimer(self)
        self._monitor.timeout.connect(self.poll)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        header = PageHeader("Power Supply", "Keysight E3632A over RS-232: set voltage and current, "
                            "switch the output and measure it.")
        layout.addWidget(header)
        layout.addWidget(self._build_connection())

        cards = QHBoxLayout()
        self.volts_card = StatCard("Measured voltage", "—")
        self.amps_card = StatCard("Measured current", "—")
        self.output_card = StatCard("Output", "—")
        for card in (self.volts_card, self.amps_card, self.output_card):
            cards.addWidget(card)
        layout.addLayout(cards)

        grid = QGridLayout()
        grid.addWidget(self._build_settings(), 0, 0)
        grid.addWidget(self._build_output(), 0, 1)
        grid.addWidget(self._build_protection(), 1, 0)
        grid.addWidget(self._build_scpi(), 1, 1)
        layout.addLayout(grid)

        self.log_view = HexView()
        self.log_view.setMaximumBlockCount(5000)
        layout.addWidget(self.log_view, 1)

        self.refresh_ports()
        self._set_connected(False)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    # -- layout ------------------------------------------------------------------
    def _build_connection(self) -> QWidget:
        box = QGroupBox("Connection")
        row = QHBoxLayout(box)
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.setMinimumWidth(220)
        refresh = QPushButton("↻")
        refresh.setToolTip("Look for serial ports again")
        refresh.clicked.connect(self.refresh_ports)
        self.baud = QComboBox()
        self.baud.addItems([str(b) for b in BAUD_RATES])
        self.baud.setCurrentText("9600")
        self.parity = QComboBox()
        self.parity.addItems(list(PARITIES))
        self.connect_button = QPushButton("Connect")
        self.connect_button.setObjectName("Primary")
        self.connect_button.clicked.connect(self.toggle_connection)
        self.state = QLabel()
        for label, widget in (("Port", self.port), (None, refresh), ("Baud", self.baud), ("Parity", self.parity)):
            if label:
                row.addWidget(QLabel(label))
            row.addWidget(widget)
        row.addWidget(self.connect_button)
        row.addWidget(self.state, 1)
        return box

    def _build_settings(self) -> QWidget:
        box = QGroupBox("Settings")
        form = QFormLayout(box)
        self.range = QComboBox()
        self.range.addItem("15 V / 7 A", "P15V")
        self.range.addItem("30 V / 4 A", "P30V")
        self.range.currentIndexChanged.connect(self._range_limits)
        self.volts = _spin(RANGES["P15V"][0], "V", 5.0)
        self.amps = _spin(RANGES["P15V"][1], "A", 0.5)
        buttons = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.setObjectName("Primary")
        apply.clicked.connect(self.apply_settings)
        read = QPushButton("Read back")
        read.clicked.connect(self.read_settings)
        buttons.addWidget(apply)
        buttons.addWidget(read)
        form.addRow("Range", self.range)
        form.addRow("Voltage", self.volts)
        form.addRow("Current limit", self.amps)
        form.addRow(buttons)
        self._controls = [box]
        return box

    def _build_output(self) -> QWidget:
        box = QGroupBox("Output")
        col = QVBoxLayout(box)
        buttons = QHBoxLayout()
        on = QPushButton("Output ON")
        on.setObjectName("Primary")
        on.clicked.connect(lambda: self._run(lambda p: (p.output_on(), p.output_state())[1], self._show_output,
                                             "output on"))
        off = QPushButton("Output OFF")
        off.setObjectName("Danger")
        off.clicked.connect(lambda: self._run(lambda p: (p.output_off(), p.output_state())[1], self._show_output,
                                              "output off"))
        buttons.addWidget(on)
        buttons.addWidget(off)
        col.addLayout(buttons)
        measure_row = QHBoxLayout()
        measure = QPushButton("Measure")
        measure.clicked.connect(self.poll)
        self.monitor = QCheckBox("Monitor every")
        self.monitor.toggled.connect(self._toggle_monitor)
        self.interval = QSpinBox()
        self.interval.setRange(250, 60000)
        self.interval.setSingleStep(250)
        self.interval.setValue(1000)
        self.interval.setSuffix(" ms")
        self.interval.valueChanged.connect(lambda ms: self._monitor.setInterval(ms))
        measure_row.addWidget(measure)
        measure_row.addWidget(self.monitor)
        measure_row.addWidget(self.interval)
        measure_row.addStretch(1)
        col.addLayout(measure_row)
        other = QHBoxLayout()
        for text, call, what in (("Reset (*RST)", lambda p: p.reset(), "reset"),
                                 ("Read errors", lambda p: p.errors(), "errors"),
                                 ("Beep", lambda p: p.beep(), "beep")):
            button = QPushButton(text)
            button.clicked.connect(lambda _=False, c=call, w=what: self._run(c, self._log_result(w), w))
            other.addWidget(button)
        col.addLayout(other)
        col.addStretch(1)
        self._controls.append(box)
        return box

    def _build_protection(self) -> QWidget:
        box = QGroupBox("Protection")
        form = QFormLayout(box)
        self.ovp_on = QCheckBox("Over-voltage at")
        self.ovp = _spin(32.0, "V", 6.0)
        self.ocp_on = QCheckBox("Over-current at")
        self.ocp = _spin(7.5, "A", 1.0)
        form.addRow(self.ovp_on, self.ovp)
        form.addRow(self.ocp_on, self.ocp)
        buttons = QHBoxLayout()
        apply = QPushButton("Apply")
        apply.clicked.connect(self.apply_protection)
        check = QPushButton("Check trips")
        check.clicked.connect(lambda: self._run(lambda p: p.protection_tripped(), self._log_result("tripped"),
                                                "check trips"))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: self._run(lambda p: p.clear_protection(), self._log_result("cleared"),
                                                "clear protection"))
        for button in (apply, check, clear):
            buttons.addWidget(button)
        form.addRow(buttons)
        self._controls.append(box)
        return box

    def _build_scpi(self) -> QWidget:
        box = QGroupBox("SCPI command")
        col = QVBoxLayout(box)
        hint = QLabel("A command ending in ? is a query and its reply is logged.")
        hint.setObjectName("Dim")
        hint.setWordWrap(True)
        row = QHBoxLayout()
        self.scpi = QLineEdit()
        self.scpi.setPlaceholderText("e.g. MEAS:VOLT?  or  DISP:TEXT \"HELLO\"")
        self.scpi.returnPressed.connect(self.send_scpi)
        send = QPushButton("Send")
        send.clicked.connect(self.send_scpi)
        row.addWidget(self.scpi, 1)
        row.addWidget(send)
        col.addWidget(hint)
        col.addLayout(row)
        col.addStretch(1)
        self._controls.append(box)
        return box

    # -- connection ------------------------------------------------------------------
    def refresh_ports(self) -> None:
        """Fill the port list with this machine's serial ports, keeping the typed one."""
        current = self.port.currentText()
        self.port.clear()
        for device, description in available_ports():
            self.port.addItem(f"{device} — {description}" if description != device else device, device)
        if current:
            self.port.setCurrentText(current)

    def _port_name(self) -> str:
        index = self.port.currentIndex()
        if index >= 0 and self.port.itemText(index) == self.port.currentText():
            return self.port.itemData(index) or self.port.currentText()
        return self.port.currentText().split(" — ")[0].strip()

    def toggle_connection(self) -> None:
        """Connect to the port shown, or disconnect if connected."""
        if self.psu is not None:
            self.disconnect_psu()
            return
        port = self._port_name()
        if not port:
            self._log("pick or type a serial port first", theme.WARN)
            return
        baud, parity = int(self.baud.currentText()), self.parity.currentText()
        self.connect_button.setEnabled(False)
        self.state.setText(f"connecting to {port}…")
        self._log(f"connecting to {port} at {baud} baud, parity {parity}")
        self._submit(lambda: KeysightE3632A_RS232(port, baudrate=baud, parity=parity), self._connected)

    def _connected(self, psu: KeysightE3632A_RS232 | None, error: Exception | None) -> None:
        self.connect_button.setEnabled(True)
        if error is not None:
            self._log(f"connect failed: {error}", theme.ERROR)
            self._set_connected(False)
            return
        self.psu = psu
        self._log(f"connected: {psu.idn}", theme.OK)
        self._set_connected(True)
        self.read_settings()
        self.poll()

    def disconnect_psu(self) -> None:
        """Stop monitoring and close the port (the supply returns to front-panel control)."""
        self.monitor.setChecked(False)
        psu, self.psu = self.psu, None
        self._set_connected(False)
        if psu is not None:
            self._submit(psu.close, lambda _r, e: self._log(f"close failed: {e}" if e else "disconnected",
                                                            theme.ERROR if e else None))

    def shutdown(self) -> None:
        """Close the instrument when the application quits."""
        self._monitor.stop()
        psu, self.psu = self.psu, None
        if psu is not None:
            try:
                self._worker.submit(psu.close).result(timeout=5)
            except Exception:  # a stuck port must not block quitting
                pass
        self._worker.shutdown(wait=False, cancel_futures=True)

    def _set_connected(self, connected: bool) -> None:
        for box in self._controls:
            box.setEnabled(connected)
        for widget in (self.port, self.baud, self.parity):
            widget.setEnabled(not connected)
        self.connect_button.setText("Disconnect" if connected else "Connect")
        self.connect_button.setObjectName("Danger" if connected else "Primary")
        self.connect_button.style().unpolish(self.connect_button)
        self.connect_button.style().polish(self.connect_button)
        if connected and self.psu is not None:
            self.state.setText(f"● {self.psu.port} · {self.psu.idn}")
            self.state.setStyleSheet(f"color: {theme.OK};")
        else:
            self.state.setText("● Disconnected")
            self.state.setStyleSheet(f"color: {theme.TEXT_DIM};")
            for card in (self.volts_card, self.amps_card, self.output_card):
                card.set_value("—")

    # -- actions ------------------------------------------------------------------------
    def apply_settings(self) -> None:
        """Send range, voltage and current limit, then read them back."""
        rng, volts, amps = self.range.currentData(), self.volts.value(), self.amps.value()

        def call(p: KeysightE3632A_RS232) -> tuple[str, float, float]:
            p.set_range(rng)
            p.set_voltage(volts)
            p.set_current(amps)
            return p.get_range(), p.get_voltage(), p.get_current()

        self._run(call, self._show_settings, f"apply {rng} {volts:.3f} V {amps:.3f} A")

    def read_settings(self) -> None:
        """Read range, voltage and current settings from the supply into the inputs."""
        self._run(lambda p: (p.get_range(), p.get_voltage(), p.get_current()), self._show_settings, "read settings")

    def _show_settings(self, values: tuple[str, float, float]) -> None:
        rng, volts, amps = values
        index = self.range.findData(rng)
        if index >= 0:
            self.range.setCurrentIndex(index)
        self.volts.setValue(volts)
        self.amps.setValue(amps)
        self._log(f"settings: range {rng}, {volts:.4f} V, {amps:.4f} A limit")

    def apply_protection(self) -> None:
        """Set or switch off over-voltage and over-current protection."""
        ovp = self.ovp.value() if self.ovp_on.isChecked() else None
        ocp = self.ocp.value() if self.ocp_on.isChecked() else None

        def call(p: KeysightE3632A_RS232) -> str:
            p.set_over_voltage_protection(ovp)
            p.set_over_current_protection(ocp)
            return f"OVP {'off' if ovp is None else f'{ovp:.3f} V'}, OCP {'off' if ocp is None else f'{ocp:.3f} A'}"

        self._run(call, self._log_result("protection"), "apply protection")

    def poll(self) -> None:
        """Measure voltage, current and output state (skipped while a previous poll is running)."""
        if self.psu is None or self._polling:
            return
        self._polling = True

        def done(result: Any, error: Exception | None) -> None:
            self._polling = False
            if error is not None:
                self._log(f"measure failed: {error}", theme.ERROR)
                self.monitor.setChecked(False)
                return
            volts, amps, on = result
            self.volts_card.set_value(f"{volts:.4f} V")
            self.amps_card.set_value(f"{amps:.4f} A")
            self._show_output(on)

        psu = self.psu
        self._submit(lambda: (psu.measure_voltage(), psu.measure_current(), psu.output_state()), done)

    def _toggle_monitor(self, enabled: bool) -> None:
        if enabled:
            self._monitor.start(self.interval.value())
        else:
            self._monitor.stop()

    def _show_output(self, on: bool) -> None:
        self.output_card.set_value("ON" if on else "OFF", theme.OK if on else theme.TEXT_DIM)

    def send_scpi(self) -> None:
        """Send the typed SCPI command; queries log their reply."""
        command = self.scpi.text().strip()
        if not command:
            return
        if command.endswith("?"):
            self._run(lambda p: p.query(command), lambda reply: self._log(f"{command} → {reply}"), command)
        else:
            self._run(lambda p: p.write(command), lambda _r: self._log(f"sent {command}"), command)

    # -- worker plumbing --------------------------------------------------------------------
    def _run(self, call: Callable[[KeysightE3632A_RS232], Any], on_ok: Callable[[Any], None], what: str) -> None:
        """Run ``call(psu)`` on the worker thread, then ``on_ok(result)`` here; errors are logged."""
        psu = self.psu
        if psu is None:
            self._log("not connected", theme.WARN)
            return

        def done(result: Any, error: Exception | None) -> None:
            if error is not None:
                self._log(f"{what} failed: {error}", theme.ERROR)
            else:
                on_ok(result)

        self._submit(lambda: call(psu), done)

    def _submit(self, call: Callable[[], Any], callback: Callable[[Any, Exception | None], None]) -> None:
        def task() -> None:
            try:
                result, error = call(), None
            except Exception as exc:  # reported in the page's log
                result, error = None, exc
            self._bridge.done.emit(callback, result, error)

        self._worker.submit(task)

    @staticmethod
    def _finished(callback: Callable[[Any, Exception | None], None], result: Any, error: Any) -> None:
        callback(result, error)

    def _log_result(self, what: str) -> Callable[[Any], None]:
        def show(result: Any) -> None:
            if result is None:
                self._log(f"{what}: done")
            elif isinstance(result, list):
                self._log(f"{what}: {', '.join(result) if result else 'none'}")
            else:
                self._log(f"{what}: {result}")
        return show

    def _range_limits(self) -> None:
        max_v, max_a = RANGES[self.range.currentData() or "P15V"]
        self.volts.setMaximum(max_v)
        self.amps.setMaximum(max_a)

    def _log(self, text: str, color: str | None = None) -> None:
        stamp = time.strftime("%H:%M:%S")
        line = f"{stamp}  {text}"
        if color:
            self.log_view.appendHtml(f'<span style="color:{color}">{_escape(line)}</span>')
        else:
            self.log_view.appendPlainText(line)


def _spin(maximum: float, unit: str, value: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0.0, maximum)
    spin.setDecimals(3)
    spin.setSingleStep(0.1)
    spin.setSuffix(f" {unit}")
    spin.setValue(value)
    return spin


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def register(registry) -> None:
    """Plugin entry point: add the Power Supply page.

    Args:
        registry: Page registry to add the page to.
    """
    registry.add_page("power_supply", "Power Supply", PowerSupplyPage,
                      description="Keysight E3632A power supply over RS-232")
