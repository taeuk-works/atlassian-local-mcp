"""mcp-atlassian 실행 환경 구성, 프로세스 구동 및 OAuth cloud_id 자동 탐지."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from atlassian_local_mcp.config import (
    AppConfig,
    get_attachments_dir,
    get_token_file_path,
    normalize_url,
    save_config,
)
from atlassian_local_mcp.presets import get_scopes_string, get_tools_csv
from atlassian_local_mcp.secrets import SecretStorageError, get_client_secret

ACCESSIBLE_RESOURCES_URL = "https://api.atlassian.com/oauth/token/accessible-resources"


def build_env(
    cfg: AppConfig,
    client_secret: str,
    *,
    stdio: bool = False,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """mcp-atlassian 실행용 환경변수 딕셔너리를 구성한다."""
    env = dict(os.environ if base_env is None else base_env)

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


def run_server(
    cfg: AppConfig,
    *,
    stdio: bool = False,
    log_file: Path | None = None,
) -> int:
    """mcp-atlassian 서버를 HTTP(streamable-http) 또는 stdio 모드로 실행한다."""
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

    try:
        if log_file is not None and not stdio:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            with log_file.open("a", encoding="utf-8") as fp:
                completed = subprocess.run(
                    cmd,
                    env=env,
                    stdout=fp,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            return completed.returncode

        completed = subprocess.run(cmd, env=env, check=False)
        return completed.returncode
    except KeyboardInterrupt:
        return 0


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


def discover_cloud_id_from_token_file(
    client_id: str,
    *,
    token_path: Path | None = None,
) -> str | None:
    """OAuth 토큰 파일에서 cloud_id 값을 추출한다."""
    data = read_token_file(client_id, token_path=token_path)
    if not data:
        return None
    cloud_id = data.get("cloud_id")
    if isinstance(cloud_id, str) and cloud_id.strip():
        return cloud_id.strip()
    return None


def fetch_accessible_resources(
    access_token: str,
    *,
    timeout: float = 10.0,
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
    try:
        with urlopen(req, timeout=timeout) as resp:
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
) -> str | None:
    """토큰 파일 또는 accessible-resources API에서 cloud_id를 탐지해 config.toml에 저장한다."""
    cloud_id = discover_cloud_id_from_token_file(
        cfg.oauth.client_id, token_path=token_path
    )

    if not cloud_id:
        token_data = read_token_file(cfg.oauth.client_id, token_path=token_path)
        access_token = token_data.get("access_token") if token_data else None
        if isinstance(access_token, str) and access_token.strip():
            resources = fetch_accessible_resources(access_token.strip())
            cloud_id = match_cloud_id_for_site(resources, cfg.atlassian.site_url)

    if cloud_id and cfg.oauth.cloud_id != cloud_id:
        cfg.oauth.cloud_id = cloud_id
        save_config(cfg, path=config_path)

    return cloud_id
