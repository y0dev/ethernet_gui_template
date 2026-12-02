"""Workflow server settings: validation and YAML files."""

from __future__ import annotations

import pytest

from app.core.config import AppConfig
from app.core.server_settings import (
    ServerSettings,
    ServerSettingsError,
    load_server_settings,
    save_server_settings,
)


def test_yaml_round_trip_and_config(tmp_path):
    """Settings saved as YAML load back the same and are stored in the runtime config."""
    settings = ServerSettings("tcp_server", "127.0.0.1", 6000, {"type": "delimiter", "delimiter_hex": "0d0a"})
    path = tmp_path / "cfg" / "server.yaml"
    save_server_settings(settings, path)
    assert "port: 6000" in path.read_text(encoding="utf-8")
    loaded = load_server_settings(path)
    assert loaded == settings
    config = AppConfig()
    loaded.apply_to(config)
    assert (config.workflow_server_host, config.workflow_server_port) == ("127.0.0.1", 6000)
    assert ServerSettings.from_config(config) == settings


def test_partial_file_without_server_key(tmp_path):
    """The ``server:`` key is optional and missing keys keep their defaults."""
    path = tmp_path / "s.yml"
    path.write_text("transport: udp_server\nport: 7000\n", encoding="utf-8")
    assert load_server_settings(path) == ServerSettings("udp_server", "0.0.0.0", 7000, {"type": "raw"})


@pytest.mark.parametrize("text, message", [
    ("server: {port: 70000}", "port"),
    ("server: {transport: tcp_client}", "transport"),
    ("server: {prot: 5000}", "unknown keys"),
    ("server: {framing: {type: delimiter, delimiter_hex: zz}}", "framing"),
    ("- just a list", "mapping"),
    ("server: [unclosed", "cannot read"),
])
def test_invalid_files_are_rejected(tmp_path, text, message):
    """Invalid values, unknown keys and broken YAML raise ``ServerSettingsError``."""
    path = tmp_path / "bad.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ServerSettingsError, match=message):
        load_server_settings(path)
