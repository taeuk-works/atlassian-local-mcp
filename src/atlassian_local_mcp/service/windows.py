"""Windows 작업 스케줄러(Task Scheduler) 기반 백그라운드 서비스 관리."""

from __future__ import annotations

import getpass
import os
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

from atlassian_local_mcp.config import (
    CONFIG_ENV_VAR,
    AppConfig,
    get_log_file_path,
)
from atlassian_local_mcp.service import ServiceError, ServiceManager, ServiceStatus

TASK_NAME = "AtlassianLocalMCP"
TASK_XML_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"


def resolve_windows_python(python_executable: str | None = None) -> str:
    """콘솔 창 미노출 실행을 위해 pythonw.exe를 우선 탐색하고 없으면 원래 Python으로 폴백한다."""
    exe_path = Path(python_executable or sys.executable)
    if exe_path.name.lower() == "pythonw.exe":
        return str(exe_path)

    pythonw_candidate = exe_path.with_name("pythonw.exe")
    if pythonw_candidate.is_file():
        return str(pythonw_candidate)

    return str(exe_path)


def get_current_windows_user() -> str:
    """현재 로그인 사용자 식별자(DOMAIN\\USER 또는 username)를 반환한다."""
    username = os.environ.get("USERNAME", "").strip() or getpass.getuser()
    domain = os.environ.get("USERDOMAIN", "").strip()
    if domain and "\\" not in username:
        return f"{domain}\\{username}"
    return username


def _quote_windows_command(command: str) -> str:
    """실행 경로에 공백이 포함된 경우 Windows Task Scheduler용으로 따옴표 인용한다."""
    stripped = command.strip()
    if " " in stripped and not (stripped.startswith('"') and stripped.endswith('"')):
        return f'"{stripped}"'
    return stripped


def build_task_scheduler_xml(
    cfg: AppConfig,
    *,
    python_executable: str | None = None,
    log_file: Path | None = None,
    task_name: str = TASK_NAME,
    author: str = "atlassian-local-mcp",
    user_id: str | None = None,
    config_env_override: str | None = None,
) -> bytes:
    """Windows Task Scheduler 등록용 UTF-16 XML 바이트를 생성한다."""
    _ = (cfg, task_name)
    py_exe = _quote_windows_command(resolve_windows_python(python_executable))
    log_path = log_file if log_file is not None else get_log_file_path()
    resolved_user = (user_id or get_current_windows_user()).strip()
    cfg_override = (
        config_env_override
        if config_env_override is not None
        else os.environ.get(CONFIG_ENV_VAR, "").strip()
    )

    ET.register_namespace("", TASK_XML_NAMESPACE)

    def _el(
        tag: str,
        text: str | None = None,
        attrib: dict[str, str] | None = None,
    ) -> ET.Element:
        elem = ET.Element(f"{{{TASK_XML_NAMESPACE}}}{tag}", attrib or {})
        if text is not None:
            elem.text = text
        return elem

    task = _el("Task", attrib={"version": "1.2"})

    # 등록 메타정보
    reg_info = _el("RegistrationInfo")
    reg_info.append(_el("Author", author))
    reg_info.append(_el("Description", "Atlassian Local MCP Server (ONLOGON background task)"))
    task.append(reg_info)

    # 로그인 시 자동 실행 트리거 (ONLOGON, 현재 사용자 대상)
    triggers = _el("Triggers")
    logon_trigger = _el("LogonTrigger")
    logon_trigger.append(_el("Enabled", "true"))
    if resolved_user:
        logon_trigger.append(_el("UserId", resolved_user))
    triggers.append(logon_trigger)
    task.append(triggers)

    # 실행 주체 (현재 대화형 사용자, 최소 권한)
    principals = _el("Principals")
    principal = _el("Principal", attrib={"id": "Author"})
    if resolved_user:
        principal.append(_el("UserId", resolved_user))
    principal.append(_el("LogonType", "InteractiveToken"))
    principal.append(_el("RunLevel", "LeastPrivilege"))
    principals.append(principal)
    task.append(principals)

    # 실행 정책 설정 (RestartOnFailure는 Windows 스키마 기준 최소 PT1M, Count 1~255)
    settings = _el("Settings")
    settings.append(_el("MultipleInstancesPolicy", "IgnoreNew"))
    settings.append(_el("DisallowStartIfOnBatteries", "false"))
    settings.append(_el("StopIfGoingOnBatteries", "false"))
    settings.append(_el("AllowHardTerminate", "true"))
    settings.append(_el("StartWhenAvailable", "true"))
    settings.append(_el("RunOnlyIfNetworkAvailable", "false"))
    settings.append(_el("AllowStartOnDemand", "true"))
    settings.append(_el("Enabled", "true"))
    settings.append(_el("Hidden", "true"))
    settings.append(_el("ExecutionTimeLimit", "PT0S"))

    restart = _el("RestartOnFailure")
    restart.append(_el("Interval", "PT1M"))
    restart.append(_el("Count", "10"))
    settings.append(restart)
    task.append(settings)

    # 실행 커맨드
    arg_parts = ["-m atlassian_local_mcp serve"]
    if cfg_override:
        arg_parts.append(f'--config "{cfg_override}"')
    arg_parts.append(f'--log-file "{log_path}"')

    actions = _el("Actions", attrib={"Context": "Author"})
    exec_action = _el("Exec")
    exec_action.append(_el("Command", py_exe))
    exec_action.append(_el("Arguments", " ".join(arg_parts)))
    actions.append(exec_action)
    task.append(actions)

    ET.indent(task, space="  ")
    tree = ET.ElementTree(task)
    # Windows schtasks /XML은 UTF-16 인코딩을 표준으로 요구한다.
    return ET.tostring(tree.getroot(), encoding="utf-16", xml_declaration=True)


class WindowsServiceManager(ServiceManager):
    """Windows schtasks 기반 서비스 제어 래퍼."""

    def __init__(
        self,
        *,
        task_name: str = TASK_NAME,
        log_file: Path | None = None,
    ) -> None:
        self.task_name = task_name
        self.log_file = log_file if log_file is not None else get_log_file_path()

    def _run_schtasks(
        self,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        """schtasks 명령을 실행한다."""
        cmd = ["schtasks", *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
        except OSError as exc:
            raise ServiceError(f"schtasks 실행에 실패했습니다: {exc}") from exc

        if check and proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise ServiceError(
                f"schtasks {' '.join(args)} 실패 (exit={proc.returncode}): {detail}"
            )
        return proc

    def install(self, cfg: AppConfig) -> Path | None:
        """작업 스케줄러 XML을 생성해 등록하고 즉시 실행한다."""
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        xml_bytes = build_task_scheduler_xml(
            cfg,
            log_file=self.log_file,
            task_name=self.task_name,
        )

        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix="atlassian-local-mcp-",
                suffix=".xml",
                delete=False,
            ) as tmp:
                tmp.write(xml_bytes)
                tmp_path = Path(tmp.name)

            self._run_schtasks(
                ["/Create", "/TN", self.task_name, "/XML", str(tmp_path), "/F"]
            )
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

        self.start()
        return None

    def uninstall(self) -> None:
        """작업을 중지하고 작업 스케줄러에서 삭제한다."""
        self._run_schtasks(["/End", "/TN", self.task_name], check=False)
        self._run_schtasks(["/Delete", "/TN", self.task_name, "/F"], check=False)

    def start(self) -> None:
        """등록된 작업을 즉시 실행한다."""
        self._run_schtasks(["/Run", "/TN", self.task_name])

    def stop(self) -> None:
        """실행 중인 작업을 중지한다."""
        self._run_schtasks(["/End", "/TN", self.task_name], check=False)

    def restart(
        self,
        *,
        wait_timeout: float = 5.0,
        poll_interval: float = 0.25,
    ) -> None:
        """작업을 중지한 뒤 실제로 종료될 때까지 짧게 대기 후 다시 실행한다."""
        self.stop()
        deadline = time.monotonic() + wait_timeout
        while time.monotonic() < deadline:
            st = self.status()
            if not st.running:
                break
            time.sleep(poll_interval)
        self.start()

    def status(self) -> ServiceStatus:
        """schtasks /Query 출력으로 작업 등록·실행 상태를 조회한다."""
        proc = self._run_schtasks(
            ["/Query", "/TN", self.task_name, "/FO", "LIST", "/V"],
            check=False,
        )
        if proc.returncode != 0:
            return ServiceStatus(
                installed=False,
                running=False,
                detail="작업 스케줄러에 등록되어 있지 않습니다.",
            )

        output = proc.stdout
        status_line = ""
        for line in output.splitlines():
            lowered = line.strip().lower()
            if lowered.startswith("status:") or line.strip().startswith("상태:"):
                status_line = line.split(":", 1)[1].strip()
                break

        running = status_line.lower() in ("running", "실행 중")
        detail = f"작업 스케줄러 상태: {status_line or '확인됨'}"
        return ServiceStatus(
            installed=True,
            running=running,
            detail=detail,
        )
