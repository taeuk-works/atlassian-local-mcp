"""macOS launchd LaunchAgent 기반 백그라운드 서비스 관리."""

from __future__ import annotations

import os
import plistlib
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from atlassian_local_mcp.config import (
    CONFIG_ENV_VAR,
    AppConfig,
    get_log_file_path,
)
from atlassian_local_mcp.service import ServiceError, ServiceManager, ServiceStatus

SERVICE_LABEL = "com.atlassian-local-mcp.server"


def get_default_plist_path(label: str = SERVICE_LABEL) -> Path:
    """사용자 LaunchAgents plist 기본 경로를 반환한다."""
    return Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"


def build_launchd_plist(
    cfg: AppConfig,
    *,
    python_executable: str | None = None,
    log_file: Path | None = None,
    label: str = SERVICE_LABEL,
    config_env_override: str | None = None,
) -> bytes:
    """launchd plist XML 바이트를 생성한다."""
    py_exe = python_executable or sys.executable
    log_path = log_file if log_file is not None else get_log_file_path()

    env_vars: dict[str, str] = {
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    cfg_override = (
        config_env_override
        if config_env_override is not None
        else os.environ.get(CONFIG_ENV_VAR, "").strip()
    )
    if cfg_override:
        env_vars[CONFIG_ENV_VAR] = cfg_override

    if cfg.server.ca_bundle:
        env_vars["SSL_CERT_FILE"] = cfg.server.ca_bundle
        env_vars["REQUESTS_CA_BUNDLE"] = cfg.server.ca_bundle

    plist_data: dict[str, Any] = {
        "Label": label,
        "ProgramArguments": [py_exe, "-m", "atlassian_local_mcp", "serve"],
        "RunAtLoad": True,
        "KeepAlive": True,
        "ThrottleInterval": 30,
        "StandardOutPath": str(log_path),
        "StandardErrorPath": str(log_path),
        "EnvironmentVariables": env_vars,
    }
    return plistlib.dumps(plist_data, fmt=plistlib.FMT_XML)


class MacOSServiceManager(ServiceManager):
    """macOS launchctl(bootstrap/bootout/kickstart/print) 래퍼."""

    def __init__(
        self,
        *,
        label: str = SERVICE_LABEL,
        plist_path: Path | None = None,
        log_file: Path | None = None,
    ) -> None:
        self.label = label
        self.plist_path = (
            plist_path if plist_path is not None else get_default_plist_path(label)
        )
        self.log_file = log_file if log_file is not None else get_log_file_path()

    @property
    def gui_domain(self) -> str:
        """현재 로그인 사용자의 launchd GUI 도메인 문자열을 반환한다."""
        return f"gui/{os.getuid()}"

    @property
    def service_target(self) -> str:
        """launchctl 대상 서비스 식별자(gui/<uid>/<label>)를 반환한다."""
        return f"{self.gui_domain}/{self.label}"

    def _run_launchctl(
        self,
        args: list[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        """launchctl 명령을 실행한다."""
        cmd = ["launchctl", *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                errors="replace",
                check=False,
            )
        except OSError as exc:
            raise ServiceError(f"launchctl 실행에 실패했습니다: {exc}") from exc

        if check and proc.returncode != 0:
            detail = (proc.stderr or proc.stdout).strip()
            raise ServiceError(
                f"launchctl {' '.join(args)} 실패 (exit={proc.returncode}): {detail}"
            )
        return proc

    def install(self, cfg: AppConfig) -> Path:
        """plist를 생성하고 launchd에 등록·실행한다."""
        self.plist_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)

        # 이미 등록된 서비스가 있으면 안전하게 먼저 해제한다.
        self._run_launchctl(["bootout", self.service_target], check=False)

        plist_bytes = build_launchd_plist(
            cfg,
            log_file=self.log_file,
            label=self.label,
        )
        self.plist_path.write_bytes(plist_bytes)

        self._run_launchctl(["bootstrap", self.gui_domain, str(self.plist_path)])
        return self.plist_path

    def uninstall(self) -> None:
        """launchd에서 서비스를 해제하고 plist 파일을 삭제한다."""
        self._run_launchctl(["bootout", self.service_target], check=False)
        if self.plist_path.exists():
            self.plist_path.unlink()

    def start(self) -> None:
        """등록된 launchd 서비스를 시작한다. 이미 실행 중이면 강제 종료하지 않는다."""
        if not self.plist_path.exists():
            raise ServiceError(
                f"plist 파일이 없습니다({self.plist_path}). "
                "먼저 'atlassian-local-mcp service install'을 실행하세요."
            )
        check_proc = self._run_launchctl(["print", self.service_target], check=False)
        if check_proc.returncode == 0:
            self._run_launchctl(["kickstart", self.service_target])
        else:
            self._run_launchctl(["bootstrap", self.gui_domain, str(self.plist_path)])

    def stop(self) -> None:
        """실행 중인 launchd 서비스를 중지한다."""
        self._run_launchctl(["bootout", self.service_target], check=False)

    def restart(self) -> None:
        """launchd 서비스를 강제 재시작한다."""
        if not self.plist_path.exists():
            raise ServiceError(
                f"plist 파일이 없습니다({self.plist_path}). "
                "먼저 'atlassian-local-mcp service install'을 실행하세요."
            )
        check_proc = self._run_launchctl(["print", self.service_target], check=False)
        if check_proc.returncode == 0:
            self._run_launchctl(["kickstart", "-k", self.service_target])
        else:
            self._run_launchctl(["bootstrap", self.gui_domain, str(self.plist_path)])

    def status(self) -> ServiceStatus:
        """launchctl print 출력에서 서비스 등록·실행 상태와 PID를 조회한다."""
        installed = self.plist_path.exists()
        proc = self._run_launchctl(["print", self.service_target], check=False)
        if proc.returncode != 0:
            if installed:
                return ServiceStatus(
                    installed=True,
                    running=False,
                    detail="plist는 존재하지만 launchd에 로드되지 않았습니다.",
                )
            return ServiceStatus(
                installed=False,
                running=False,
                detail="서비스가 등록되어 있지 않습니다.",
            )

        output = proc.stdout
        state_match = re.search(r"state\s*=\s*(\S+)", output)
        pid_match = re.search(r"\bpid\s*=\s*(\d+)", output)

        state = state_match.group(1) if state_match else "unknown"
        pid = int(pid_match.group(1)) if pid_match else None
        running = state == "running" or pid is not None

        detail = f"launchd 상태: {state}" + (f" (PID {pid})" if pid is not None else "")
        return ServiceStatus(
            installed=True,
            running=running,
            detail=detail,
            pid=pid,
        )
