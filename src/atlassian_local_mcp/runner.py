"""mcp-atlassian 실행 환경 구성, 프로세스 구동 및 OAuth cloud_id 자동 탐지."""

from __future__ import annotations

import json
import os
import shutil
import signal
import ssl
import subprocess
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import keyring
from keyring.errors import KeyringError

from atlassian_local_mcp.config import (
    AppConfig,
    ConfigError,
    get_attachments_dir,
    get_token_file_path,
    is_loopback_host,
    normalize_url,
    save_config,
)
from atlassian_local_mcp.presets import get_scopes_string, get_tools_csv
from atlassian_local_mcp.secrets import SecretStorageError, get_client_secret

ACCESSIBLE_RESOURCES_URL = "https://api.atlassian.com/oauth/token/accessible-resources"
MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE = "mcp-atlassian-oauth"
DEFAULT_SHUTDOWN_TIMEOUT = 8.0


def build_env(
    cfg: AppConfig,
    client_secret: str,
    *,
    stdio: bool = False,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """mcp-atlassian 실행용 환경변수 딕셔너리를 구성한다."""
    # 런타임 변조 대비 이중 보안 차단: 비루프백 호스트 + 전역 자격 증명 폴백 금지
    if (
        not stdio
        and cfg.server.allow_global_cred_fallback
        and not is_loopback_host(cfg.server.host)
    ):
        raise ConfigError(
            f"보안 정책 위반: 비루프백 호스트('{cfg.server.host}')에서는 "
            "ALLOW_GLOBAL_CRED_FALLBACK=true를 허용하지 않습니다."
        )

    env = dict(os.environ if base_env is None else base_env)

    # 백그라운드/Windows pythonw 환경에서 로그 버퍼링 및 UTF-8 인코딩 문제 방지
    env.setdefault("PYTHONUNBUFFERED", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    scope_str = cfg.oauth.scope_override or get_scopes_string(cfg.server.profile)
    tools_csv = get_tools_csv(
        cfg.server.profile,
        extra_tools=cfg.server.extra_tools,
        disabled_tools=cfg.server.disabled_tools,
    )

    env["ATLASSIAN_OAUTH_CLIENT_ID"] = cfg.oauth.client_id
    env["ATLASSIAN_OAUTH_CLIENT_SECRET"] = client_secret
    env["ATLASSIAN_OAUTH_REDIRECT_URI"] = cfg.oauth.redirect_uri
    env["ATLASSIAN_OAUTH_SCOPE"] = scope_str
    env["CONFLUENCE_URL"] = cfg.atlassian.confluence_url
    env["JIRA_URL"] = cfg.atlassian.jira_url
    env["READ_ONLY_MODE"] = "true" if cfg.server.profile == "readonly" else "false"
    env["ENABLED_TOOLS"] = tools_csv
    env["MCP_ATLASSIAN_USE_SYSTEM_TRUSTSTORE"] = (
        "true" if cfg.server.use_system_truststore else "false"
    )

    # 사내 CA 번들이 지정된 경우 표준 TLS 환경변수로 일관 전달한다.
    if cfg.server.ca_bundle:
        env["SSL_CERT_FILE"] = cfg.server.ca_bundle
        env["REQUESTS_CA_BUNDLE"] = cfg.server.ca_bundle

    # 선택 항목은 값이 있을 때만 설정하고, 없으면 기존 환경변수 잔여값을 제거한다.
    if cfg.oauth.cloud_id:
        env["ATLASSIAN_OAUTH_CLOUD_ID"] = cfg.oauth.cloud_id
    else:
        env.pop("ATLASSIAN_OAUTH_CLOUD_ID", None)

    if cfg.atlassian.jira_projects:
        env["JIRA_PROJECTS_FILTER"] = ",".join(cfg.atlassian.jira_projects)
    else:
        env.pop("JIRA_PROJECTS_FILTER", None)

    if cfg.atlassian.confluence_spaces:
        env["CONFLUENCE_SPACES_FILTER"] = ",".join(cfg.atlassian.confluence_spaces)
    else:
        env.pop("CONFLUENCE_SPACES_FILTER", None)

    if stdio:
        env.pop("ALLOW_GLOBAL_CRED_FALLBACK", None)
    else:
        env["ALLOW_GLOBAL_CRED_FALLBACK"] = (
            "true" if cfg.server.allow_global_cred_fallback else "false"
        )

    return env


def find_mcp_atlassian_executable(
    *,
    python_executable: str | None = None,
    platform_name: str | None = None,
) -> Path:
    """현재 Python 가상환경의 mcp-atlassian 실행 파일을 우선 탐색하고 PATH로 폴백한다."""
    py_exe = Path(python_executable or sys.executable)
    plat = platform_name or sys.platform
    bin_dir = py_exe.parent

    candidates: list[Path] = []
    if plat == "win32":
        candidates.extend([bin_dir / "mcp-atlassian.exe", bin_dir / "mcp-atlassian"])
    else:
        candidates.append(bin_dir / "mcp-atlassian")

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    found = shutil.which("mcp-atlassian")
    if found:
        return Path(found)

    raise FileNotFoundError(
        "mcp-atlassian 실행 파일을 찾을 수 없습니다. "
        "패키지가 올바르게 설치되었는지 확인하세요."
    )


def _require_client_secret(cfg: AppConfig) -> str:
    """설정된 client_id에 해당하는 시크릿을 keyring에서 필수 조회한다."""
    secret = get_client_secret(cfg.oauth.client_id)
    if not secret:
        raise SecretStorageError(
            "OS 자격 증명 저장소에 OAuth Client Secret이 없습니다.\n"
            "'atlassian-local-mcp init'을 다시 실행해 Client Secret을 저장하세요."
        )
    return secret


def _terminate_child_gracefully(
    proc: subprocess.Popen[Any],
    *,
    timeout: float = DEFAULT_SHUTDOWN_TIMEOUT,
) -> int:
    """자식 프로세스에 종료 시그널을 전달하고 제한 시간 초과 시 강제 종료한다."""
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            return proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            return proc.wait()
    return proc.returncode if proc.returncode is not None else 0


def run_server(
    cfg: AppConfig,
    *,
    stdio: bool = False,
    log_file: Path | None = None,
    shutdown_timeout: float = DEFAULT_SHUTDOWN_TIMEOUT,
) -> int:
    """mcp-atlassian 서버를 Popen으로 실행하고 SIGTERM/SIGINT를 자식 프로세스에 안전하게 전달한다."""
    client_secret = _require_client_secret(cfg)
    executable = find_mcp_atlassian_executable()
    env = build_env(cfg, client_secret, stdio=stdio)

    # 첨부파일 디렉터리가 없으면 미리 생성해 둔다.
    get_attachments_dir().mkdir(parents=True, exist_ok=True)

    if stdio:
        cmd = [str(executable), "--transport", "stdio"]
    else:
        cmd = [
            str(executable),
            "--transport",
            "streamable-http",
            "--host",
            cfg.server.host,
            "--port",
            str(cfg.server.port),
            "--path",
            "/mcp",
        ]

    popen_kwargs: dict[str, Any] = {"env": env}
    if not stdio and sys.platform == "win32":
        popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        popen_kwargs["stdin"] = subprocess.DEVNULL

    log_fp = None
    if log_file is not None and not stdio:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_fp = log_file.open("a", encoding="utf-8")
        popen_kwargs["stdout"] = log_fp
        popen_kwargs["stderr"] = subprocess.STDOUT

    proc: subprocess.Popen[Any] | None = None
    previous_handlers: dict[int, Any] = {}
    can_register_signals = threading.current_thread() is threading.main_thread()
    stop_requested = False

    def _handle_signal(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass

    try:
        proc = subprocess.Popen(cmd, **popen_kwargs)

        if can_register_signals:
            for sig_name in ("SIGTERM", "SIGINT"):
                sig = getattr(signal, sig_name, None)
                if sig is None:
                    continue
                try:
                    previous_handlers[sig] = signal.getsignal(sig)
                    signal.signal(sig, _handle_signal)
                except (OSError, ValueError):
                    pass

        while True:
            try:
                returncode = proc.wait(timeout=0.5)
                break
            except subprocess.TimeoutExpired:
                if stop_requested:
                    _terminate_child_gracefully(proc, timeout=shutdown_timeout)
                    return 0
            except KeyboardInterrupt:
                stop_requested = True
                _terminate_child_gracefully(proc, timeout=shutdown_timeout)
                return 0

        return 0 if stop_requested else returncode
    finally:
        for sig, prev in previous_handlers.items():
            try:
                signal.signal(sig, prev)
            except (OSError, ValueError):
                pass
        if proc is not None and proc.poll() is None:
            _terminate_child_gracefully(proc, timeout=shutdown_timeout)
        if log_fp is not None:
            log_fp.close()


def run_oauth_setup(cfg: AppConfig) -> int:
    """mcp-atlassian의 OAuth 3LO 대화형 인증 마법사를 실행한다."""
    client_secret = _require_client_secret(cfg)
    executable = find_mcp_atlassian_executable()
    env = build_env(cfg, client_secret, stdio=False)

    cmd = [str(executable), "--oauth-setup"]
    try:
        completed = subprocess.run(cmd, env=env, check=False)
        return completed.returncode
    except KeyboardInterrupt:
        return 130


def read_token_file(
    client_id: str,
    *,
    token_path: Path | None = None,
) -> dict[str, Any] | None:
    """OAuth 토큰 JSON 파일을 읽어 딕셔너리로 반환한다. 없거나 손상되면 None을 반환한다."""
    target = token_path if token_path is not None else get_token_file_path(client_id)
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def read_token_from_keyring(client_id: str) -> dict[str, Any] | None:
    """mcp-atlassian이 keyring에 저장한 OAuth 토큰 JSON을 폴백 조회한다."""
    cleaned = client_id.strip()
    if not cleaned:
        return None

    for username in (f"oauth-{cleaned}", cleaned):
        try:
            raw = keyring.get_password(MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE, username)
        except KeyringError:
            return None
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def load_oauth_token_data(
    client_id: str,
    *,
    token_path: Path | None = None,
    allow_keyring: bool | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """토큰 파일을 우선 조회하고, 없으면 keyring에서 폴백 조회한다.

    반환값은 (토큰 딕셔너리 또는 None, 출처 문자열) 튜플이다.
    """
    target = token_path if token_path is not None else get_token_file_path(client_id)
    file_data = read_token_file(client_id, token_path=target)
    if file_data is not None:
        return file_data, str(target)

    # 명시적인 token_path가 주어지지 않은 경우 기본적으로 keyring 폴백을 시도한다.
    use_keyring = (token_path is None) if allow_keyring is None else allow_keyring
    if use_keyring:
        keyring_data = read_token_from_keyring(client_id)
        if keyring_data is not None:
            return keyring_data, f"keyring({MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE})"

    return None, str(target)


def discover_cloud_id_from_token_file(
    client_id: str,
    *,
    token_path: Path | None = None,
    allow_keyring: bool | None = None,
) -> str | None:
    """OAuth 토큰 파일(또는 keyring 폴백)에서 cloud_id 값을 추출한다."""
    data, _ = load_oauth_token_data(
        client_id, token_path=token_path, allow_keyring=allow_keyring
    )
    if not data:
        return None
    cloud_id = data.get("cloud_id")
    if isinstance(cloud_id, str) and cloud_id.strip():
        return cloud_id.strip()
    return None


def _build_ssl_context(
    *,
    use_system_truststore: bool = True,
    ca_bundle: str = "",
) -> ssl.SSLContext:
    """사내 CA 번들 또는 시스템 truststore를 반영한 SSLContext를 생성한다."""
    if ca_bundle.strip():
        return ssl.create_default_context(cafile=ca_bundle.strip())

    if use_system_truststore:
        try:
            import truststore

            return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        except ImportError:
            pass

    return ssl.create_default_context()


def fetch_accessible_resources(
    access_token: str,
    *,
    timeout: float = 10.0,
    use_system_truststore: bool = True,
    ca_bundle: str = "",
) -> list[dict[str, Any]]:
    """Atlassian OAuth accessible-resources API를 호출해 접근 가능한 사이트 목록을 조회한다."""
    req = Request(
        ACCESSIBLE_RESOURCES_URL,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
        },
        method="GET",
    )
    ssl_ctx = _build_ssl_context(
        use_system_truststore=use_system_truststore,
        ca_bundle=ca_bundle,
    )
    try:
        with urlopen(req, timeout=timeout, context=ssl_ctx) as resp:
            raw = resp.read().decode("utf-8")
    except (URLError, OSError) as exc:
        raise RuntimeError(
            f"Atlassian accessible-resources API 호출에 실패했습니다: {exc}"
        ) from exc

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"accessible-resources 응답 JSON 파싱에 실패했습니다: {exc}"
        ) from exc

    if not isinstance(parsed, list):
        raise RuntimeError("accessible-resources 응답 형식이 리스트가 아닙니다.")  # noqa: TRY004
    return [item for item in parsed if isinstance(item, dict)]


def match_cloud_id_for_site(
    resources: list[dict[str, Any]],
    site_url: str,
) -> str | None:
    """accessible-resources 목록에서 site_url과 일치하는 리소스의 cloud_id를 찾는다."""
    target_norm = normalize_url(site_url, field_name="site_url").lower()
    target_host = urlparse(target_norm).netloc.lower()

    # 1순위: 정규화된 전체 URL 일치
    for item in resources:
        res_url = item.get("url")
        res_id = item.get("id")
        if not isinstance(res_url, str) or not isinstance(res_id, str) or not res_id.strip():
            continue
        if res_url.strip().rstrip("/").lower() == target_norm:
            return res_id.strip()

    # 2순위: 호스트명 일치
    for item in resources:
        res_url = item.get("url")
        res_id = item.get("id")
        if not isinstance(res_url, str) or not isinstance(res_id, str) or not res_id.strip():
            continue
        if urlparse(res_url.strip()).netloc.lower() == target_host:
            return res_id.strip()

    return None


def resolve_and_save_cloud_id(
    cfg: AppConfig,
    *,
    config_path: Path | None = None,
    token_path: Path | None = None,
    allow_keyring: bool | None = None,
) -> str | None:
    """토큰 파일/keyring 또는 accessible-resources API에서 cloud_id를 탐지해 config.toml에 저장한다."""
    cloud_id = discover_cloud_id_from_token_file(
        cfg.oauth.client_id,
        token_path=token_path,
        allow_keyring=allow_keyring,
    )

    if not cloud_id:
        token_data, _ = load_oauth_token_data(
            cfg.oauth.client_id,
            token_path=token_path,
            allow_keyring=allow_keyring,
        )
        access_token = token_data.get("access_token") if token_data else None
        if isinstance(access_token, str) and access_token.strip():
            resources = fetch_accessible_resources(
                access_token.strip(),
                use_system_truststore=cfg.server.use_system_truststore,
                ca_bundle=cfg.server.ca_bundle,
            )
            cloud_id = match_cloud_id_for_site(resources, cfg.atlassian.site_url)

    if cloud_id and cfg.oauth.cloud_id != cloud_id:
        cfg.oauth.cloud_id = cloud_id
        save_config(cfg, path=config_path)

    return cloud_id
