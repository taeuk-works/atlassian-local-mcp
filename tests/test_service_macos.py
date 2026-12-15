"""macOS launchd 서비스 모듈 단위 테스트."""

from __future__ import annotations

import plistlib
from pathlib import Path

from atlassian_local_mcp.config import AppConfig, AtlassianConfig, OAuthConfig
from atlassian_local_mcp.service.macos import SERVICE_LABEL, build_launchd_plist


def test_launchd_plist_xml_structure(tmp_path: Path) -> None:
    """생성된 launchd plist가 유효한 XML이며 필수 키를 포함하는지 검증한다."""
    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo-client-id"),
    )
    log_path = tmp_path / "server.log"
    py_exe = "/opt/venv/bin/python"

    raw_bytes = build_launchd_plist(
        cfg,
        python_executable=py_exe,
        log_file=log_path,
        config_env_override=str(tmp_path / "config.toml"),
    )
    parsed = plistlib.loads(raw_bytes)

    assert parsed["Label"] == SERVICE_LABEL
    assert parsed["ProgramArguments"] == [py_exe, "-m", "atlassian_local_mcp", "serve"]
    assert parsed["RunAtLoad"] is True
    assert parsed["KeepAlive"] is True
    assert parsed["ThrottleInterval"] == 30
    assert parsed["StandardOutPath"] == str(log_path)
    assert parsed["StandardErrorPath"] == str(log_path)
    assert parsed["EnvironmentVariables"]["PYTHONUNBUFFERED"] == "1"
    assert parsed["EnvironmentVariables"]["ATLASSIAN_LOCAL_MCP_CONFIG"] == str(
        tmp_path / "config.toml"
    )
