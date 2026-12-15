"""Windows 작업 스케줄러 서비스 모듈 단위 테스트."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from atlassian_local_mcp.config import AppConfig, AtlassianConfig, OAuthConfig
from atlassian_local_mcp.service.windows import (
    TASK_XML_NAMESPACE,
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
    """생성된 Windows Task Scheduler XML이 UTF-16이며 필수 정책을 포함하는지 검증한다."""
    py_dir = tmp_path / "venv" / "Scripts"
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

    xml_bytes = build_task_scheduler_xml(
        cfg,
        python_executable=str(py_exe),
        log_file=log_path,
    )

    # UTF-16 BOM 및 디코딩 확인
    decoded = xml_bytes.decode("utf-16")
    assert "ONLOGON" in decoded

    root = ET.fromstring(xml_bytes)
    assert root.tag == _ns("Task")

    # LogonTrigger (ONLOGON)
    logon_trigger = root.find(f"{_ns('Triggers')}/{_ns('LogonTrigger')}")
    assert logon_trigger is not None
    assert logon_trigger.findtext(_ns("Enabled")) == "true"

    # Settings 검증
    settings = root.find(_ns("Settings"))
    assert settings is not None
    assert settings.findtext(_ns("MultipleInstancesPolicy")) == "IgnoreNew"
    assert settings.findtext(_ns("Hidden")) == "true"
    assert settings.findtext(_ns("ExecutionTimeLimit")) == "PT0S"

    restart = settings.find(_ns("RestartOnFailure"))
    assert restart is not None
    assert restart.findtext(_ns("Interval")) == "PT30S"
    assert restart.findtext(_ns("Count")) == "999"

    # Exec 커맨드 검증 (pythonw.exe 우선 사용)
    exec_el = root.find(f"{_ns('Actions')}/{_ns('Exec')}")
    assert exec_el is not None
    assert exec_el.findtext(_ns("Command")) == str(pyw_exe)
    args = exec_el.findtext(_ns("Arguments")) or ""
    assert "-m atlassian_local_mcp serve" in args
    assert str(log_path) in args
