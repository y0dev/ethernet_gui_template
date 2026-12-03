"""Keysight E3632A driver and Power Supply page, against a fake serial port."""

from __future__ import annotations

import pytest

from app.core.instruments.keysight_e3632a import KeysightE3632A_RS232, main


class FakeE3632A:
    """Answers SCPI like an E3632A; records every command written."""

    def __init__(self, silent: bool = False) -> None:
        self.silent = silent
        self.sent: list[str] = []
        self.pending: list[bytes] = []
        self.closed = False
        self.state = {"VOLT": 0.0, "CURR": 1.0, "OUTP": False, "RANG": "P15V"}
        self.error_queue = ['-222,"Data out of range"']

    def write(self, data: bytes) -> int:
        command = data.decode().strip()
        self.sent.append(command)
        head, _, arg = command.partition(" ")
        if head == "VOLT":
            self.state["VOLT"] = float(arg)
        elif head == "CURR":
            self.state["CURR"] = float(arg)
        elif head == "OUTP":
            self.state["OUTP"] = arg == "ON"
        elif head == "VOLT:RANG":
            self.state["RANG"] = arg
        replies = {
            "*IDN?": "HEWLETT-PACKARD,E3632A,0,1.1-5.0-1.0",
            "VOLT?": f"{self.state['VOLT']:+.5E}",
            "CURR?": f"{self.state['CURR']:+.5E}",
            "MEAS:VOLT?": f"{self.state['VOLT'] if self.state['OUTP'] else 0.0:+.5E}",
            "MEAS:CURR?": "+1.20000E-01" if self.state["OUTP"] else "+0.00000E+00",
            "OUTP?": "1" if self.state["OUTP"] else "0",
            "VOLT:RANG?": self.state["RANG"],
            "VOLT:PROT:TRIP?": "0",
            "CURR:PROT:TRIP?": "1",
        }
        if command == "SYST:ERR?":
            replies[command] = self.error_queue.pop(0) if self.error_queue else '+0,"No error"'
        if command in replies and not self.silent:
            self.pending.append(replies[command].encode() + b"\r\n")
        return len(data)

    def readline(self) -> bytes:
        return self.pending.pop(0) if self.pending else b""

    def reset_input_buffer(self) -> None:
        self.pending.clear()

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def fake():
    return FakeE3632A()


@pytest.fixture
def psu(fake):
    with KeysightE3632A_RS232("FAKE", transport=fake, command_delay=0) as psu:
        yield psu


def test_connect_enters_remote_and_identifies(psu, fake):
    assert fake.sent[:3] == ["SYST:REM", "*CLS", "*IDN?"]
    assert psu.idn.startswith("HEWLETT-PACKARD,E3632A")


def test_example_sequence(psu, fake):
    psu.set_voltage(5.0)
    assert psu.get_voltage() == 5.0
    psu.set_current(0.5)
    assert psu.get_current() == 0.5
    assert psu.measure_voltage() == 0.0  # output still off
    psu.output_on()
    assert psu.output_state() is True
    assert psu.measure_voltage() == 5.0
    assert psu.measure_current() == pytest.approx(0.12)
    psu.output_off()
    assert psu.output_state() is False
    assert "VOLT 5.0000" in fake.sent and "CURR 0.5000" in fake.sent


def test_close_returns_to_local_once(fake):
    psu = KeysightE3632A_RS232("FAKE", transport=fake, command_delay=0)
    psu.close()
    psu.close()
    assert fake.closed and fake.sent.count("SYST:LOC") == 1
    with pytest.raises(ConnectionError, match="closed"):
        psu.identify()


def test_range_protection_and_errors(psu, fake):
    psu.set_range("p30v")
    assert psu.get_range() == "P30V"
    psu.set_over_voltage_protection(12.0)
    psu.set_over_current_protection(None)
    assert ["VOLT:PROT 12.000", "VOLT:PROT:STAT ON", "CURR:PROT:STAT OFF"] == fake.sent[-3:]
    assert psu.protection_tripped() == {"ovp": False, "ocp": True}
    assert psu.errors() == ['-222,"Data out of range"']
    assert psu.errors() == []


def test_out_of_range_values_are_not_sent(psu, fake):
    count = len(fake.sent)
    for bad in (lambda: psu.set_voltage(31), lambda: psu.set_current(-1), lambda: psu.set_range("P60V")):
        with pytest.raises(ValueError):
            bad()
    assert len(fake.sent) == count


def test_no_reply_raises_connection_error_and_closes():
    fake = FakeE3632A(silent=True)
    with pytest.raises(ConnectionError, match="no reply"):
        KeysightE3632A_RS232("FAKE", transport=fake, command_delay=0)
    assert fake.closed


def test_missing_port_raises_connection_error():
    with pytest.raises(ConnectionError, match="cannot open"):
        KeysightE3632A_RS232("COM_DOES_NOT_EXIST_99")
    with pytest.raises(ValueError, match="baud"):
        KeysightE3632A_RS232("FAKE", baudrate=115200, transport=FakeE3632A())


def test_cli_lists_ports(capsys):
    assert main([]) == 0
    assert capsys.readouterr().out.strip()


def test_power_supply_page(qtbot, monkeypatch):
    from plugins import power_supply

    fake = FakeE3632A()
    monkeypatch.setattr(power_supply, "KeysightE3632A_RS232",
                        lambda port, **kw: KeysightE3632A_RS232(port, transport=fake, command_delay=0))
    page = power_supply.PowerSupplyPage(ctx=None)
    qtbot.addWidget(page)
    page.port.setCurrentText("COM9")
    page.toggle_connection()
    qtbot.waitUntil(lambda: page.psu is not None and page.output_card.value.text() == "OFF")
    assert "E3632A" in page.state.text()

    page.volts.setValue(3.3)
    page.amps.setValue(0.25)
    page.apply_settings()
    qtbot.waitUntil(lambda: "3.3000 V" in page.log_view.toPlainText())
    assert fake.state["VOLT"] == 3.3 and fake.state["CURR"] == 0.25

    page.psu.output_on()
    page.poll()
    qtbot.waitUntil(lambda: page.volts_card.value.text() == "3.3000 V")
    assert page.output_card.value.text() == "ON"

    page.scpi.setText("*IDN?")
    page.send_scpi()
    qtbot.waitUntil(lambda: "*IDN? → HEWLETT-PACKARD" in page.log_view.toPlainText())

    page.toggle_connection()
    qtbot.waitUntil(lambda: fake.closed)
    assert page.psu is None and page.connect_button.text() == "Connect"
    page.shutdown()
