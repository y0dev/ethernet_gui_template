"""Keysight (Agilent) E3632A DC power supply over RS-232, using SCPI.

The E3632A has one output with two ranges: 15 V / 7 A (``P15V``) and
30 V / 4 A (``P30V``). Over RS-232 it needs:

* the baud rate and parity set on the front panel (I/O Config): 9600 baud,
  8 data bits, no parity are the defaults; it always uses 2 stop bits;
* DTR/DSR handshaking, so use a full null-modem cable (pins 4 and 6 crossed);
* ``SYST:REM`` before any other command, which this driver sends on connect.
  ``close()`` sends ``SYST:LOC`` to give the front panel back.

Example::

    psu = KeysightE3632A_RS232("COM3")
    try:
        psu.identify()
        psu.set_voltage(5.0)
        psu.set_current(0.5)
        psu.output_on()
        print(psu.measure_voltage(), psu.measure_current())
        psu.output_off()
    finally:
        psu.close()

or ``with KeysightE3632A_RS232("COM3") as psu: ...``.
Run ``python -m app.core.instruments.keysight_e3632a COM3`` for a quick check.

Every failure to talk to the instrument raises ``ConnectionError``; values out
of range raise ``ValueError`` before anything is sent.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Protocol

try:  # imported at module level so the executable build bundles pyserial
    import serial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover - reported when a port is opened
    serial = None
    list_ports = None

log = logging.getLogger(__name__)

#: Output ranges: name -> (max volts, max amps)
RANGES: dict[str, tuple[float, float]] = {"P15V": (15.45, 7.21), "P30V": (30.9, 4.12)}
BAUD_RATES = (300, 600, 1200, 2400, 4800, 9600)
PARITIES = {"none": "N", "even": "E", "odd": "O"}


class SerialLike(Protocol):
    """The part of ``serial.Serial`` the driver uses (tests pass a fake)."""

    def write(self, data: bytes) -> Any: ...
    def readline(self) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


def available_ports() -> list[tuple[str, str]]:
    """List the serial ports on this machine.

    Returns:
        ``(device, description)`` pairs, e.g. ``("COM3", "USB Serial Port (COM3)")``;
        empty if pyserial is not installed.
    """
    if list_ports is None:
        return []
    return [(p.device, p.description or p.device) for p in sorted(list_ports.comports(), key=lambda p: p.device)]


class KeysightE3632A_RS232:  # noqa: N801 - name matches the instrument and existing scripts
    """Control one E3632A over a serial port.

    Calls are serialised with a lock, so one instance may be shared between
    threads (for example a GUI worker and a polling timer).
    """

    def __init__(self, port: str, baudrate: int = 9600, parity: str = "none", timeout: float = 2.0,
                 command_delay: float = 0.05, transport: SerialLike | None = None,
                 check_identity: bool = True) -> None:
        """Open the port, put the supply in remote mode and check it answers.

        Args:
            port: Serial port, e.g. ``"COM3"`` or ``"/dev/ttyUSB0"``.
            baudrate: Must match the supply's I/O Config (default 9600).
            parity: ``"none"`` (8 data bits), ``"even"`` or ``"odd"`` (7 data bits).
            timeout: Seconds to wait for a reply line.
            command_delay: Seconds to wait after each command; the E3632A drops
                commands sent back to back over RS-232.
            transport: An already open serial-like object, used instead of opening
                ``port`` (for tests or another adapter).
            check_identity: Ask ``*IDN?`` on connect and fail if nothing answers.

        Raises:
            ConnectionError: If the port cannot be opened or the supply does not answer.
            ValueError: If ``baudrate`` or ``parity`` is not one the E3632A supports.
        """
        if baudrate not in BAUD_RATES:
            raise ValueError(f"baud rate {baudrate} not supported (use one of {', '.join(map(str, BAUD_RATES))})")
        if parity not in PARITIES:
            raise ValueError(f"parity {parity!r} not supported (use none, even or odd)")
        self.port = port
        self.command_delay = command_delay
        self.idn = ""
        self._lock = threading.RLock()
        self._ser: SerialLike | None = transport or self._open(port, baudrate, parity, timeout)
        try:
            self._ser.reset_input_buffer()
            self.write("SYST:REM")
            self.write("*CLS")
            if check_identity:
                self.identify()
        except Exception:
            self.close()
            raise
        log.info("E3632A connected", extra={"context": {"port": port, "idn": self.idn}})

    @staticmethod
    def _open(port: str, baudrate: int, parity: str, timeout: float) -> SerialLike:
        if serial is None:
            raise ConnectionError("pyserial is not installed: pip install pyserial")
        try:
            return serial.Serial(
                port=port, baudrate=baudrate,
                bytesize=serial.EIGHTBITS if parity == "none" else serial.SEVENBITS,
                parity=PARITIES[parity], stopbits=serial.STOPBITS_TWO,
                timeout=timeout, write_timeout=timeout, dsrdtr=True,
            )
        except (serial.SerialException, OSError, ValueError) as exc:
            raise ConnectionError(f"cannot open {port}: {exc}") from exc

    # -- context manager ---------------------------------------------------
    def __enter__(self) -> KeysightE3632A_RS232:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        """True until :meth:`close` is called."""
        return self._ser is not None

    # -- raw SCPI ------------------------------------------------------------
    def write(self, command: str) -> None:
        """Send one SCPI command that has no reply.

        Args:
            command: SCPI text without the line ending, e.g. ``"VOLT 5"``.

        Raises:
            ConnectionError: If the port is closed or the write fails.
        """
        with self._lock:
            ser = self._require_open()
            log.debug("E3632A <- %s", command)
            try:
                ser.write(command.encode("ascii") + b"\n")
            except Exception as exc:
                raise ConnectionError(f"write to {self.port} failed: {exc}") from exc
            if self.command_delay:
                time.sleep(self.command_delay)

    def query(self, command: str) -> str:
        """Send a SCPI query and return its reply line.

        Args:
            command: SCPI query, e.g. ``"MEAS:VOLT?"``.

        Returns:
            The reply without the line ending.

        Raises:
            ConnectionError: If the write fails or no reply arrives within the timeout.
        """
        with self._lock:
            self.write(command)
            try:
                raw = self._require_open().readline()
            except Exception as exc:
                raise ConnectionError(f"read from {self.port} failed: {exc}") from exc
            if not raw.endswith(b"\n"):
                raise ConnectionError(f"no reply to {command!r} from {self.port} (check cable, baud rate and parity)")
            reply = raw.decode("ascii", errors="replace").strip()
            log.debug("E3632A -> %s", reply)
            return reply

    def _require_open(self) -> SerialLike:
        if self._ser is None:
            raise ConnectionError("the E3632A connection is closed")
        return self._ser

    def _query_float(self, command: str) -> float:
        reply = self.query(command)
        try:
            return float(reply)
        except ValueError as exc:
            raise ConnectionError(f"unexpected reply to {command!r}: {reply!r}") from exc

    # -- identity and state ----------------------------------------------------
    def identify(self) -> str:
        """Read the identity string (``*IDN?``).

        Returns:
            e.g. ``"HEWLETT-PACKARD,E3632A,0,1.1-5.0-1.0"``.
        """
        self.idn = self.query("*IDN?")
        log.info("E3632A identity: %s", self.idn)
        return self.idn

    def reset(self) -> None:
        """Reset to the power-on state (``*RST``): output off, 0 V, range P15V."""
        self.write("*RST")
        self.write("*CLS")

    def errors(self) -> list[str]:
        """Read and clear the error queue (``SYST:ERR?`` until it is empty).

        Returns:
            The errors, e.g. ``['-222,"Data out of range"']``; empty when none.
        """
        found = []
        for _ in range(20):  # the queue holds at most 20 errors
            reply = self.query("SYST:ERR?")
            if reply.startswith(("+0", "0")):
                break
            found.append(reply)
        return found

    def beep(self) -> None:
        """Sound the front-panel beeper."""
        self.write("SYST:BEEP")

    # -- settings --------------------------------------------------------------
    def set_range(self, name: str) -> None:
        """Select the output range.

        Args:
            name: ``"P15V"`` (15 V / 7 A) or ``"P30V"`` (30 V / 4 A).

        Raises:
            ValueError: If ``name`` is not a range.
        """
        name = name.upper()
        if name not in RANGES:
            raise ValueError(f"range {name!r} not supported (use P15V or P30V)")
        self.write(f"VOLT:RANG {name}")

    def get_range(self) -> str:
        """Read the selected range.

        Returns:
            ``"P15V"`` or ``"P30V"``.
        """
        return self.query("VOLT:RANG?").upper()

    def set_voltage(self, volts: float) -> None:
        """Set the voltage limit.

        Args:
            volts: 0 to 30.9 V (above 15.45 V the supply must be on the P30V range).

        Raises:
            ValueError: If ``volts`` is outside the instrument's limits.
        """
        _check(volts, RANGES["P30V"][0], "voltage", "V")
        self.write(f"VOLT {volts:.4f}")
        log.info("E3632A voltage set to %.4f V", volts)

    def get_voltage(self) -> float:
        """Read the voltage setting (``VOLT?``), not the measured output."""
        return self._query_float("VOLT?")

    def set_current(self, amps: float) -> None:
        """Set the current limit.

        Args:
            amps: 0 to 7.21 A (above 4.12 A the supply must be on the P15V range).

        Raises:
            ValueError: If ``amps`` is outside the instrument's limits.
        """
        _check(amps, RANGES["P15V"][1], "current", "A")
        self.write(f"CURR {amps:.4f}")
        log.info("E3632A current limit set to %.4f A", amps)

    def get_current(self) -> float:
        """Read the current-limit setting (``CURR?``), not the measured output."""
        return self._query_float("CURR?")

    def apply(self, volts: float, amps: float) -> None:
        """Set voltage and current limit in one command (``APPL``)."""
        _check(volts, RANGES["P30V"][0], "voltage", "V")
        _check(amps, RANGES["P15V"][1], "current", "A")
        self.write(f"APPL {volts:.4f},{amps:.4f}")

    # -- measurements ----------------------------------------------------------
    def measure_voltage(self) -> float:
        """Measure the output voltage (``MEAS:VOLT?``)."""
        value = self._query_float("MEAS:VOLT?")
        log.info("E3632A measured %.4f V", value)
        return value

    def measure_current(self) -> float:
        """Measure the output current (``MEAS:CURR?``)."""
        value = self._query_float("MEAS:CURR?")
        log.info("E3632A measured %.4f A", value)
        return value

    # -- output ------------------------------------------------------------------
    def output_on(self) -> None:
        """Switch the output on."""
        self.write("OUTP ON")
        log.info("E3632A output ON")

    def output_off(self) -> None:
        """Switch the output off."""
        self.write("OUTP OFF")
        log.info("E3632A output OFF")

    def output_state(self) -> bool:
        """Read whether the output is on (``OUTP?``)."""
        return self.query("OUTP?").strip() in ("1", "ON")

    # -- protection ----------------------------------------------------------------
    def set_over_voltage_protection(self, volts: float | None) -> None:
        """Set and enable over-voltage protection, or disable it with ``None``."""
        if volts is None:
            self.write("VOLT:PROT:STAT OFF")
            return
        _check(volts, 32.0, "OVP level", "V")
        self.write(f"VOLT:PROT {volts:.3f}")
        self.write("VOLT:PROT:STAT ON")

    def set_over_current_protection(self, amps: float | None) -> None:
        """Set and enable over-current protection, or disable it with ``None``."""
        if amps is None:
            self.write("CURR:PROT:STAT OFF")
            return
        _check(amps, 7.5, "OCP level", "A")
        self.write(f"CURR:PROT {amps:.3f}")
        self.write("CURR:PROT:STAT ON")

    def protection_tripped(self) -> dict[str, bool]:
        """Read whether over-voltage or over-current protection has tripped.

        Returns:
            ``{"ovp": bool, "ocp": bool}``.
        """
        return {"ovp": self.query("VOLT:PROT:TRIP?") == "1", "ocp": self.query("CURR:PROT:TRIP?") == "1"}

    def clear_protection(self) -> None:
        """Clear tripped protection (remove the fault first)."""
        self.write("VOLT:PROT:CLE")
        self.write("CURR:PROT:CLE")

    # -- close -----------------------------------------------------------------------
    def close(self) -> None:
        """Give the front panel back (``SYST:LOC``) and close the port. Safe to call twice."""
        with self._lock:
            ser, self._ser = self._ser, None
            if ser is None:
                return
            try:
                ser.write(b"SYST:LOC\n")
            except Exception:  # the port may already be gone
                pass
            try:
                ser.close()
            finally:
                log.info("E3632A disconnected", extra={"context": {"port": self.port}})


def _check(value: float, maximum: float, what: str, unit: str) -> None:
    if not 0 <= value <= maximum:
        raise ValueError(f"{what} {value} {unit} is outside 0 to {maximum} {unit}")


def main(argv: list[str] | None = None) -> int:
    """Command-line check: identify, set 5 V / 0.5 A, output on for a few seconds, off.

    Args:
        argv: Arguments, default ``sys.argv[1:]``.

    Returns:
        Exit status.
    """
    import argparse

    parser = argparse.ArgumentParser(description="Quick check of a Keysight E3632A over RS-232.")
    parser.add_argument("port", nargs="?", help="serial port, e.g. COM3 (omit to list ports)")
    parser.add_argument("--baud", type=int, default=9600)
    parser.add_argument("--volts", type=float, default=5.0)
    parser.add_argument("--amps", type=float, default=0.5)
    parser.add_argument("--seconds", type=float, default=5.0, help="how long the output stays on")
    args = parser.parse_args(argv)
    if not args.port:
        for device, description in available_ports() or [("(none)", "no serial ports found")]:
            print(f"{device:12} {description}")
        return 0
    try:
        with KeysightE3632A_RS232(args.port, baudrate=args.baud) as psu:
            print("identity:", psu.idn)
            psu.set_voltage(args.volts)
            psu.set_current(args.amps)
            print(f"set {psu.get_voltage():.4f} V, {psu.get_current():.4f} A")
            psu.output_on()
            time.sleep(args.seconds)
            print(f"measured {psu.measure_voltage():.4f} V, {psu.measure_current():.4f} A")
            psu.output_off()
            for error in psu.errors():
                print("instrument error:", error)
    except ConnectionError as exc:
        print(exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
