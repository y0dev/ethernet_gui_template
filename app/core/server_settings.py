"""Workflow server settings: one object, kept in the runtime config, loadable from YAML.

The settings live in ``data/config.json`` (``workflow_server_*`` keys) so the
last server is remembered. They can also be shared as a YAML file, chosen in
the Server menu or with ``project.json`` -> ``server_config``::

    # server.yaml
    server:
      transport: tcp_server        # tcp_server or udp_server
      host: 0.0.0.0                # bind address; 0.0.0.0 = every interface
      port: 5000
      framing:                     # TCP only; see create_framer()
        type: delimiter
        delimiter_hex: 0a

The top-level ``server:`` key is optional.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .compatibility.framing import create_framer
from .config import AppConfig

TRANSPORTS = ("tcp_server", "udp_server")
#: keys accepted in a server YAML file
KEYS = ("transport", "host", "port", "framing")


class ServerSettingsError(ValueError):
    """A server settings file is unreadable or holds invalid values."""


@dataclass
class ServerSettings:
    transport: str = "tcp_server"
    host: str = "0.0.0.0"
    port: int = 5000
    framing: dict[str, Any] = field(default_factory=lambda: {"type": "raw"})

    def validate(self) -> None:
        """Check the transport, port and framing.

        Raises:
            ServerSettingsError: If a value is invalid.
        """
        if self.transport not in TRANSPORTS:
            raise ServerSettingsError(f"transport must be one of {list(TRANSPORTS)}, not {self.transport!r}")
        if not isinstance(self.host, str):
            raise ServerSettingsError("host must be text, e.g. 0.0.0.0")
        if not isinstance(self.port, int) or isinstance(self.port, bool) or not 1 <= self.port <= 65535:
            raise ServerSettingsError("port must be a whole number between 1 and 65535")
        if not isinstance(self.framing, dict):
            raise ServerSettingsError("framing must be a mapping, e.g. {type: raw}")
        try:
            create_framer(self.framing)
        except Exception as exc:
            raise ServerSettingsError(f"framing: {exc}") from exc

    @classmethod
    def from_config(cls, config: AppConfig) -> ServerSettings:
        """Read the remembered server settings.

        Args:
            config: Runtime configuration.

        Returns:
            The settings.
        """
        return cls(config.workflow_server_transport, config.workflow_server_host,
                   config.workflow_server_port, dict(config.workflow_server_framing))

    def apply_to(self, config: AppConfig) -> None:
        """Store these settings in the runtime configuration (not saved to disk).

        Args:
            config: Runtime configuration to update.

        Raises:
            ServerSettingsError: If the settings are invalid.
        """
        self.validate()
        config.workflow_server_transport = self.transport
        config.workflow_server_host = self.host.strip() or "0.0.0.0"
        config.workflow_server_port = self.port
        config.workflow_server_framing = dict(self.framing)

    def to_dict(self) -> dict[str, Any]:
        """Return the settings as written to a YAML file.

        Returns:
            ``{"server": {...}}``.
        """
        return {"server": {"transport": self.transport, "host": self.host, "port": self.port,
                           "framing": dict(self.framing)}}

    @classmethod
    def from_dict(cls, data: Any) -> ServerSettings:
        """Build settings from a decoded YAML/JSON document.

        Missing keys keep their defaults.

        Args:
            data: ``{"server": {...}}`` or the inner mapping.

        Returns:
            The validated settings.

        Raises:
            ServerSettingsError: If the document is not a mapping, has unknown
                keys or invalid values.
        """
        if isinstance(data, dict) and "server" in data:
            data = data["server"]
        if not isinstance(data, dict):
            raise ServerSettingsError("expected a mapping with transport, host, port and framing")
        unknown = sorted(set(data) - set(KEYS))
        if unknown:
            raise ServerSettingsError(f"unknown keys {unknown} (allowed: {list(KEYS)})")
        settings = cls(**{k: v for k, v in data.items()})
        if settings.host is None:
            settings.host = "0.0.0.0"
        settings.host = str(settings.host)
        settings.validate()
        return settings


def _yaml():
    """Import PyYAML with an install hint when it is missing."""
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - PyYAML is in requirements.txt
        raise ServerSettingsError("YAML support needs PyYAML: pip install pyyaml") from exc
    return yaml


def load_server_settings(path: str | Path) -> ServerSettings:
    """Read server settings from a YAML (or JSON) file.

    Args:
        path: File to read.

    Returns:
        The validated settings.

    Raises:
        ServerSettingsError: If the file cannot be read or is invalid.
    """
    path = Path(path)
    yaml = _yaml()
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ServerSettingsError(f"cannot read {path}: {exc}") from exc
    try:
        return ServerSettings.from_dict(data)
    except ServerSettingsError as exc:
        raise ServerSettingsError(f"{path.name}: {exc}") from exc


def save_server_settings(settings: ServerSettings, path: str | Path) -> None:
    """Write server settings to a YAML file.

    Args:
        settings: Settings to write.
        path: Destination; parent folders are created.

    Raises:
        ServerSettingsError: If the settings are invalid.
    """
    settings.validate()
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = _yaml().safe_dump(settings.to_dict(), sort_keys=False, default_flow_style=False)
    path.write_text("# Workflow server settings (Server > Load from YAML…)\n" + text, encoding="utf-8")
