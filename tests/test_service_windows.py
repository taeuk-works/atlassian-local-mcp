"""Windows 작업 스케줄러 서비스 모듈 단위 테스트."""

from __future__ import annotations

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from atlassian_local_mcp.config import AppConfig, AtlassianConfig, OAuthConfig
from atlassian_local_mcp.service.windows import (
    TASK_NAME,
    TASK_XML_NAMESPACE,
    WindowsServiceManager,
    build_task_scheduler_xml,
    resolve_windows_python,
)


def _ns(tag: str) -> str:
    return f"{{{TASK_XML_NAMESPACE}}}{tag}"


def test_resolve_windows_python_prefers_pythonw(tmp_path: Path) -> None:
    """pythonw.exe가 존재하면 우선 선택하고, 없으면 python.exe로 폴백하는지 검증한다."""
    py_dir = tmp_path / "Scripts"
    py_dir.mkdir()
    py_exe = py_dir / "python.exe"
    py_exe.write_text("", encoding="utf-8")

    # pythonw.exe가 없으면 python.exe로 폴백
    assert resolve_windows_python(str(py_exe)) == str(py_exe)

    # pythonw.exe가 있으면 우선 선택
    pyw_exe = py_dir / "pythonw.exe"
    pyw_exe.write_text("", encoding="utf-8")
    assert resolve_windows_python(str(py_exe)) == str(pyw_exe)


def test_task_scheduler_xml_valid_utf16_and_settings(tmp_path: Path) -> None:
    """생성된 Windows Task Scheduler XML이 스키마 규격(PT1M, Count<=255, UserId, 인용, --config)을 충족하는지 검증한다."""
    py_dir = tmp_path / "My Program" / "Scripts"
    py_dir.mkdir(parents=True)
    py_exe = py_dir / "python.exe"
    pyw_exe = py_dir / "pythonw.exe"
    py_exe.write_text("", encoding="utf-8")
    pyw_exe.write_text("", encoding="utf-8")

    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo-client-id"),
    )
    log_path = tmp_path / "server.log"
    custom_cfg = tmp_path / "custom.toml"

    xml_bytes = build_task_scheduler_xml(
        cfg,
        python_executable=str(py_exe),
        log_file=log_path,
        user_id="CORP\\demo-user",
        config_env_override=str(custom_cfg),
    )

    decoded = xml_bytes.decode("utf-16")
    assert "ONLOGON" in decoded

    root = ET.fromstring(xml_bytes)
    assert root.tag == _ns("Task")

    # LogonTrigger (ONLOGON + UserId)
    logon_trigger = root.find(f"{_ns('Triggers')}/{_ns('LogonTrigger')}")
    assert logon_trigger is not None
    assert logon_trigger.findtext(_ns("Enabled")) == "true"
    assert logon_trigger.findtext(_ns("UserId")) == "CORP\\demo-user"

    # Principal UserId
    principal = root.find(f"{_ns('Principals')}/{_ns('Principal')}")
    assert principal is not None
    assert principal.findtext(_ns("UserId")) == "CORP\\demo-user"

    # Settings 검증 (Windows 스키마 제약: Interval >= PT1M, Count 1..255)
    settings = root.find(_ns("Settings"))
    assert settings is not None
    assert settings.findtext(_ns("MultipleInstancesPolicy")) == "IgnoreNew"
    assert settings.findtext(_ns("Hidden")) == "true"
    assert settings.findtext(_ns("ExecutionTimeLimit")) == "PT0S"

    restart = settings.find(_ns("RestartOnFailure"))
    assert restart is not None
    assert restart.findtext(_ns("Interval")) == "PT1M"
    count = int(restart.findtext(_ns("Count")) or "0")
    assert 1 <= count <= 255
    assert count == 10

    # Exec 커맨드 검증 (공백 경로 인용 + pythonw.exe 우선 + --config 전달)
    exec_el = root.find(f"{_ns('Actions')}/{_ns('Exec')}")
    assert exec_el is not None
    assert exec_el.findtext(_ns("Command")) == f'"{pyw_exe}"'
    args = exec_el.findtext(_ns("Arguments")) or ""
    assert "-m atlassian_local_mcp serve" in args
    assert f'--config "{custom_cfg}"' in args
    assert f'--log-file "{log_path}"' in args


def test_windows_service_manager_lifecycle_and_restart_wait(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """WindowsServiceManager의 install/start/stop/restart(종료 대기)/status/uninstall 호출을 검증한다."""
    calls: list[list[str]] = []
    query_states = ["Status: Running\n", "Status: Ready\n"]

    def fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs.get("errors") == "replace"
        calls.append(cmd)
        if cmd[1] == "/Query":
            state_out = query_states.pop(0) if query_states else "Status: Ready\n"
            return subprocess.CompletedProcess(cmd, 0, stdout=state_out, stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="SUCCESS", stderr="")

    monkeypatch.setattr("atlassian_local_mcp.service.windows.subprocess.run", fake_run)
    monkeypatch.setattr("atlassian_local_mcp.service.windows.time.sleep", lambda _s: None)

    mgr = WindowsServiceManager(log_file=tmp_path / "server.log")
    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo-client-id"),
    )

    # install (/Create + /Run)
    mgr.install(cfg)
    assert any(c[:3] == ["schtasks", "/Create", "/TN"] for c in calls)
    assert ["schtasks", "/Run", "/TN", TASK_NAME] in calls

    # restart: /End -> /Query 폴링(Running -> Ready) -> /Run
    calls.clear()
    mgr.restart(wait_timeout=1.0, poll_interval=0.01)
    assert calls[0] == ["schtasks", "/End", "/TN", TASK_NAME]
    assert calls[-1] == ["schtasks", "/Run", "/TN", TASK_NAME]
    query_calls = [c for c in calls if c[1] == "/Query"]
    assert len(query_calls) == 2

    # status (Ready -> installed=True, running=False)
    st = mgr.status()
    assert st.installed is True
    assert st.running is False

    # uninstall (/End + /Delete)
    calls.clear()
    mgr.uninstall()
    assert ["schtasks", "/End", "/TN", TASK_NAME] in calls
    assert ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"] in calls
