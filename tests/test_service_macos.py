"""macOS launchd 서비스 모듈 단위 테스트."""

from __future__ import annotations

import plistlib
import subprocess
from pathlib import Path

import pytest

from atlassian_local_mcp.config import (
    AppConfig,
    AtlassianConfig,
    OAuthConfig,
    ServerConfig,
)
from atlassian_local_mcp.service.macos import (
    SERVICE_LABEL,
    MacOSServiceManager,
    build_launchd_plist,
)


def test_launchd_plist_xml_structure_and_ca_bundle(tmp_path: Path) -> None:
    """생성된 launchd plist가 유효한 XML이며 ca_bundle 등 필수 키를 포함하는지 검증한다."""
    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo-client-id"),
        server=ServerConfig(ca_bundle="/etc/ssl/corp.pem"),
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
    assert parsed["EnvironmentVariables"]["PYTHONIOENCODING"] == "utf-8"
    assert parsed["EnvironmentVariables"]["SSL_CERT_FILE"] == "/etc/ssl/corp.pem"
    assert parsed["EnvironmentVariables"]["REQUESTS_CA_BUNDLE"] == "/etc/ssl/corp.pem"
    assert parsed["EnvironmentVariables"]["ATLASSIAN_LOCAL_MCP_CONFIG"] == str(
        tmp_path / "config.toml"
    )


def test_macos_service_manager_lifecycle(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """MacOSServiceManager의 install/start/restart/stop/status/uninstall 호출을 검증한다."""
    calls: list[list[str]] = []
    print_output = {"rc": 0, "stdout": "state = running\npid = 4321\n"}

    def fake_run(cmd: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if cmd[1] == "print":
            return subprocess.CompletedProcess(
                cmd,
                print_output["rc"],
                stdout=str(print_output["stdout"]),
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr("atlassian_local_mcp.service.macos.subprocess.run", fake_run)
    monkeypatch.setattr("atlassian_local_mcp.service.macos.os.getuid", lambda: 501)

    plist_path = tmp_path / "LaunchAgents" / f"{SERVICE_LABEL}.plist"
    log_path = tmp_path / "Logs" / "server.log"
    mgr = MacOSServiceManager(plist_path=plist_path, log_file=log_path)
    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo-client-id"),
    )

    # install
    installed = mgr.install(cfg)
    assert installed == plist_path
    assert plist_path.is_file()
    assert ["launchctl", "bootstrap", "gui/501", str(plist_path)] in calls

    # start: 이미 로드된 경우 -k 없이 kickstart 실행
    calls.clear()
    mgr.start()
    assert ["launchctl", "kickstart", f"gui/501/{SERVICE_LABEL}"] in calls
    assert not any("-k" in c for c in calls)

    # restart: -k 포함 kickstart 실행
    calls.clear()
    mgr.restart()
    assert ["launchctl", "kickstart", "-k", f"gui/501/{SERVICE_LABEL}"] in calls

    # status (running)
    st = mgr.status()
    assert st.installed is True
    assert st.running is True
    assert st.pid == 4321

    # stop & status (stopped)
    print_output["rc"] = 113
    mgr.stop()
    st_stopped = mgr.status()
    assert st_stopped.installed is True
    assert st_stopped.running is False

    # uninstall
    mgr.uninstall()
    assert not plist_path.exists()
    st_uninstalled = mgr.status()
    assert st_uninstalled.installed is False
    assert st_uninstalled.running is False
