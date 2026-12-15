"""로컬 Atlassian MCP 서버 설정·인증·서비스·엔드포인트 종합 진단 도구."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from atlassian_local_mcp import __version__
from atlassian_local_mcp.config import (
    AppConfig,
    ConfigError,
    get_attachments_dir,
    get_config_path,
    get_token_file_path,
    load_config,
)
from atlassian_local_mcp.secrets import SecretStorageError, get_client_secret
from atlassian_local_mcp.service import (
    ServiceError,
    ServiceManager,
    get_service_manager,
)

CheckStatus = Literal["ok", "warn", "fail"]


@dataclass
class CheckResult:
    """단일 진단 항목 결과."""

    name: str
    status: CheckStatus
    message: str
    hint: str = ""


def format_duration_korean(seconds: float) -> str:
    """초 단위 잔여 시간을 읽기 쉬운 한국어 표현으로 변환한다."""
    total_sec = max(0, int(seconds))
    hours, rem = divmod(total_sec, 3600)
    minutes, secs = divmod(rem, 60)

    if hours > 0:
        return f"{hours}시간 {minutes}분"
    if minutes > 0:
        return f"{minutes}분"
    return f"{secs}초"


def _parse_expires_at(value: Any) -> float | None:
    """토큰 JSON의 expires_at 값을 epoch 초(float)로 변환한다."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, str) and value.strip():
        raw = value.strip()
        try:
            return float(raw)
        except ValueError:
            pass
        try:
            iso = raw.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.timestamp()
        except ValueError:
            return None
    return None


def check_config(config_path: Path | None = None) -> tuple[CheckResult, AppConfig | None]:
    """config.toml 존재 여부와 스키마 유효성을 점검한다."""
    target = config_path if config_path is not None else get_config_path()
    try:
        cfg = load_config(target)
    except ConfigError as exc:
        return (
            CheckResult(
                name="설정 파일",
                status="fail",
                message=str(exc),
                hint="atlassian-local-mcp init 명령으로 설정 파일을 생성하세요.",
            ),
            None,
        )

    cloud_note = (
        f"cloud_id={cfg.oauth.cloud_id}"
        if cfg.oauth.cloud_id
        else "cloud_id 미설정(auth 완료 시 자동 반영)"
    )
    return (
        CheckResult(
            name="설정 파일",
            status="ok",
            message=(
                f"유효함 ({target}, profile={cfg.server.profile}, "
                f"port={cfg.server.port}, {cloud_note})"
            ),
        ),
        cfg,
    )


def check_secret(cfg: AppConfig) -> CheckResult:
    """OS 자격 증명 저장소에 Client Secret이 존재하는지 점검한다."""
    try:
        secret = get_client_secret(cfg.oauth.client_id)
    except SecretStorageError as exc:
        return CheckResult(
            name="OAuth 시크릿",
            status="fail",
            message=str(exc),
            hint="OS 자격 증명 저장소 잠금 해제 상태를 확인하세요.",
        )

    if not secret:
        return CheckResult(
            name="OAuth 시크릿",
            status="fail",
            message="OS 자격 증명 저장소에 OAuth Client Secret이 저장되어 있지 않습니다.",
            hint="atlassian-local-mcp init 명령으로 Client Secret을 등록하세요.",
        )

    return CheckResult(
        name="OAuth 시크릿",
        status="ok",
        message="OS 자격 증명 저장소에서 Client Secret 확인됨",
    )


def check_oauth_token(
    client_id: str,
    *,
    token_path: Path | None = None,
    now: float | None = None,
) -> CheckResult:
    """OAuth 토큰 파일 존재 여부 및 만료 잔여 시간을 점검한다."""
    target = token_path if token_path is not None else get_token_file_path(client_id)
    if not target.is_file():
        return CheckResult(
            name="OAuth 토큰",
            status="fail",
            message=f"토큰 파일이 없습니다: {target}",
            hint="atlassian-local-mcp auth 명령으로 OAuth 인증을 진행하세요.",
        )

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return CheckResult(
            name="OAuth 토큰",
            status="fail",
            message=f"토큰 파일을 파싱할 수 없습니다: {exc}",
            hint="atlassian-local-mcp auth 명령으로 재인증하세요.",
        )

    if not isinstance(data, dict):
        return CheckResult(
            name="OAuth 토큰",
            status="fail",
            message="토큰 파일 JSON 형식이 올바르지 않습니다.",
            hint="atlassian-local-mcp auth 명령으로 재인증하세요.",
        )

    has_refresh = bool(data.get("refresh_token"))
    expires_at = _parse_expires_at(data.get("expires_at"))
    if expires_at is None:
        return CheckResult(
            name="OAuth 토큰",
            status="warn",
            message=f"토큰 파일은 존재하지만 만료 시각(expires_at)을 확인할 수 없습니다 ({target}).",
            hint="문제가 발생하면 atlassian-local-mcp auth로 재인증하세요.",
        )

    current_ts = time.time() if now is None else now
    remaining = expires_at - current_ts

    if remaining <= 0:
        expired_ago = format_duration_korean(-remaining)
        if has_refresh:
            return CheckResult(
                name="OAuth 토큰",
                status="warn",
                message=(
                    f"액세스 토큰이 {expired_ago} 전에 만료되었습니다 "
                    "(refresh_token 존재, 요청 시 자동 갱신 시도)."
                ),
                hint="인증 오류가 지속되면 atlassian-local-mcp auth로 재인증하세요.",
            )
        return CheckResult(
            name="OAuth 토큰",
            status="fail",
            message=f"액세스 토큰이 {expired_ago} 전에 만료되었고 refresh_token이 없습니다.",
            hint="atlassian-local-mcp auth 명령으로 재인증하세요.",
        )

    remaining_text = format_duration_korean(remaining)
    if remaining < 600:
        return CheckResult(
            name="OAuth 토큰",
            status="warn",
            message=f"액세스 토큰 만료 임박 ({remaining_text} 남음).",
            hint="필요 시 atlassian-local-mcp auth로 미리 갱신하세요.",
        )

    return CheckResult(
        name="OAuth 토큰",
        status="ok",
        message=f"유효함 ({remaining_text} 남음)",
    )


def check_attachments_dir(attachments_dir: Path | None = None) -> CheckResult:
    """첨부파일 작업 디렉터리(~/.mcp-atlassian/files) 존재 여부를 점검한다."""
    target = attachments_dir if attachments_dir is not None else get_attachments_dir()
    if target.is_dir():
        return CheckResult(
            name="첨부 디렉터리",
            status="ok",
            message=f"존재함 ({target})",
        )
    return CheckResult(
        name="첨부 디렉터리",
        status="warn",
        message=f"첨부 디렉터리가 아직 없습니다 ({target}).",
        hint=f"서버를 처음 실행하면 자동 생성되며, 직접 생성하려면 디렉터리를 만드세요: {target}",
    )


def check_service(manager: ServiceManager | None = None) -> CheckResult:
    """OS 백그라운드 서비스 등록 및 실행 상태를 점검한다."""
    try:
        svc = manager if manager is not None else get_service_manager()
        status = svc.status()
    except ServiceError as exc:
        return CheckResult(
            name="백그라운드 서비스",
            status="warn",
            message=str(exc),
        )

    if status.running:
        return CheckResult(
            name="백그라운드 서비스",
            status="ok",
            message=status.detail,
        )
    if status.installed:
        return CheckResult(
            name="백그라운드 서비스",
            status="warn",
            message=status.detail,
            hint="atlassian-local-mcp service start 명령으로 서비스를 시작하세요.",
        )
    return CheckResult(
        name="백그라운드 서비스",
        status="warn",
        message=status.detail,
        hint="백그라운드 자동 실행을 원하면 atlassian-local-mcp service install을 실행하세요.",
    )


def parse_mcp_initialize_response(
    raw_body: str,
    content_type: str = "",
) -> dict[str, Any]:
    """MCP initialize 응답(JSON 또는 SSE)을 파싱하고 JSON-RPC 결과를 검증한다."""
    text = raw_body.strip()
    if not text:
        raise ValueError("MCP 서버 응답 본문이 비어 있습니다.")

    payload: dict[str, Any] | None = None
    is_sse = "text/event-stream" in content_type.lower() or any(
        line.startswith("data:") for line in text.splitlines()
    )

    if is_sse:
        # SSE 이벤트 블록(빈 줄 구분) 내 data: 라인을 조합해 JSON 파싱한다.
        event_data_lines: list[str] = []
        candidates: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                if event_data_lines:
                    candidates.append("\n".join(event_data_lines))
                    event_data_lines = []
                continue
            if stripped.startswith("data:"):
                event_data_lines.append(stripped[len("data:") :].strip())
        if event_data_lines:
            candidates.append("\n".join(event_data_lines))

        for candidate in candidates:
            if not candidate or candidate == "[DONE]":
                continue
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and ("result" in parsed or "error" in parsed):
                payload = parsed
                break
    else:
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"MCP 응답 JSON 파싱 실패: {exc}") from exc
        if isinstance(parsed, dict):
            payload = parsed

    if payload is None:
        raise ValueError("유효한 JSON-RPC 응답 페이로드를 찾지 못했습니다.")

    if "error" in payload:
        raise ValueError(f"MCP initialize 오류 응답: {payload['error']}")

    result = payload.get("result")
    if not isinstance(result, dict):
        raise ValueError("MCP initialize 응답에 result 객체가 없습니다.")  # noqa: TRY004

    return result


def check_mcp_health(
    host: str,
    port: int,
    *,
    timeout: float = 5.0,
) -> CheckResult:
    """로컬 MCP 엔드포인트에 JSON-RPC initialize 요청을 보내 헬스체크를 수행한다."""
    target_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{target_host}:{port}/mcp"

    body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {
                    "name": "atlassian-local-mcp-doctor",
                    "version": __version__,
                },
            },
        }
    ).encode("utf-8")

    req = Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )

    try:
        with urlopen(req, timeout=timeout) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw_body = resp.read().decode("utf-8", errors="replace")
    except HTTPError as exc:
        return CheckResult(
            name="MCP 헬스체크",
            status="fail",
            message=f"{url} HTTP 오류 응답 (status={exc.code})",
            hint="atlassian-local-mcp logs 명령으로 서버 로그를 확인하세요.",
        )
    except (URLError, OSError) as exc:
        return CheckResult(
            name="MCP 헬스체크",
            status="fail",
            message=f"{url} 연결 실패: {exc}",
            hint="서버가 실행 중인지 확인하세요 (atlassian-local-mcp serve 또는 service start).",
        )

    try:
        result = parse_mcp_initialize_response(raw_body, content_type=content_type)
    except ValueError as exc:
        return CheckResult(
            name="MCP 헬스체크",
            status="fail",
            message=f"{url} 응답 검증 실패: {exc}",
            hint="해당 포트에서 다른 프로세스가 실행 중인지 확인하세요.",
        )

    server_info = result.get("serverInfo")
    if isinstance(server_info, dict):
        srv_name = server_info.get("name", "unknown")
        srv_ver = server_info.get("version", "")
        label = f"{srv_name} {srv_ver}".strip()
    else:
        label = "MCP 서버"

    return CheckResult(
        name="MCP 헬스체크",
        status="ok",
        message=f"{url} 정상 응답 ({label})",
    )


def run_doctor(
    *,
    config_path: Path | None = None,
    token_path: Path | None = None,
    attachments_dir: Path | None = None,
    service_manager: ServiceManager | None = None,
) -> list[CheckResult]:
    """전체 진단 항목을 순차 실행하고 결과 목록을 반환한다."""
    results: list[CheckResult] = []

    cfg_result, cfg = check_config(config_path)
    results.append(cfg_result)

    if cfg is None:
        results.append(check_attachments_dir(attachments_dir))
        results.append(check_service(service_manager))
        return results

    results.append(check_secret(cfg))
    results.append(check_oauth_token(cfg.oauth.client_id, token_path=token_path))
    results.append(check_attachments_dir(attachments_dir))
    results.append(check_service(service_manager))
    results.append(check_mcp_health(cfg.server.host, cfg.server.port))
    return results
