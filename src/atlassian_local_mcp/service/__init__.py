"""OS별 백그라운드 서비스 관리자 공통 인터페이스 및 포트 점검 유틸리티."""

from __future__ import annotations

import socket
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from atlassian_local_mcp.config import AppConfig


class ServiceError(RuntimeError):
    """백그라운드 서비스 등록·제어 중 발생하는 예외."""


@dataclass
class ServiceStatus:
    """백그라운드 서비스 상태 정보."""

    installed: bool
    running: bool
    detail: str
    pid: int | None = None


class ServiceManager(ABC):
    """OS별 서비스 관리자 추상 기반 클래스."""

    @abstractmethod
    def install(self, cfg: AppConfig) -> Path | None:
        """서비스를 등록하고 실행한다."""

    @abstractmethod
    def uninstall(self) -> None:
        """서비스를 중지하고 등록 해제한다."""

    @abstractmethod
    def start(self) -> None:
        """서비스를 시작한다."""

    @abstractmethod
    def stop(self) -> None:
        """서비스를 중지한다."""

    @abstractmethod
    def restart(self) -> None:
        """서비스를 재시작한다."""

    @abstractmethod
    def status(self) -> ServiceStatus:
        """서비스 현재 상태를 조회한다."""


def is_port_in_use(host: str, port: int, *, timeout: float = 0.5) -> bool:
    """지정된 호스트/포트에 이미 리스닝 중인 프로세스가 있는지 확인한다."""
    check_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    try:
        with socket.create_connection((check_host, port), timeout=timeout):
            return True
    except OSError:
        return False


def get_service_manager(platform_name: str | None = None) -> ServiceManager:
    """현재 운영체제에 맞는 ServiceManager 인스턴스를 반환한다."""
    plat = platform_name or sys.platform
    if plat == "darwin":
        from atlassian_local_mcp.service.macos import MacOSServiceManager

        return MacOSServiceManager()
    if plat == "win32":
        from atlassian_local_mcp.service.windows import WindowsServiceManager

        return WindowsServiceManager()

    raise ServiceError(
        f"지원하지 않는 운영체제입니다: '{plat}'. "
        "백그라운드 서비스 자동 등록은 macOS(launchd)와 Windows(작업 스케줄러)만 지원합니다."
    )
