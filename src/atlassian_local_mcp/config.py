"""설정 파일(config.toml) 로드·저장·검증 및 OS별 표준 경로 관리."""

from __future__ import annotations

import ipaddress
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import tomli_w
from platformdirs import user_config_dir, user_log_dir

from atlassian_local_mcp.presets import validate_profile

APP_NAME = "atlassian-local-mcp"
CONFIG_ENV_VAR = "ATLASSIAN_LOCAL_MCP_CONFIG"

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 47871
DEFAULT_PROFILE = "standard"
DEFAULT_REDIRECT_URI = "http://localhost:8080/callback"


class ConfigError(ValueError):
    """설정이 유효하지 않거나 읽을 수 없을 때 발생하는 예외."""


class ConfigNotFoundError(ConfigError):
    """설정 파일이 존재하지 않을 때 발생하는 예외."""


def get_config_path() -> Path:
    """config.toml 경로를 반환한다. 환경변수가 지정되어 있으면 우선한다."""
    override = os.environ.get(CONFIG_ENV_VAR, "").strip()
    if override:
        return Path(override).expanduser()
    return Path(user_config_dir(APP_NAME, appauthor=False)) / "config.toml"


def get_log_dir() -> Path:
    """OS 표준 로그 디렉터리 경로를 반환한다."""
    return Path(user_log_dir(APP_NAME, appauthor=False))


def get_log_file_path() -> Path:
    """서버 로그 파일(server.log) 경로를 반환한다."""
    return get_log_dir() / "server.log"


def get_mcp_atlassian_dir() -> Path:
    """mcp-atlassian이 사용하는 사용자 홈 디렉터리(~/.mcp-atlassian)를 반환한다."""
    return Path.home() / ".mcp-atlassian"


def get_token_file_path(client_id: str) -> Path:
    """OAuth 토큰 파일(~/.mcp-atlassian/oauth-<client_id>.json) 경로를 반환한다."""
    return get_mcp_atlassian_dir() / f"oauth-{client_id}.json"


def get_attachments_dir() -> Path:
    """첨부파일 업로드·다운로드 기본 디렉터리(~/.mcp-atlassian/files)를 반환한다."""
    return get_mcp_atlassian_dir() / "files"


def is_loopback_host(host: str) -> bool:
    """주어진 호스트가 로컬 루프백(localhost, 127.0.0.0/8, ::1)인지 판별한다."""
    cleaned = host.strip().lower()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]
    if not cleaned:
        return False
    if cleaned == "localhost":
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def format_http_url(host: str, port: int, path: str = "/mcp") -> str:
    """IPv4/IPv6 호스트를 포함한 로컬 HTTP 엔드포인트 URL을 안전하게 포맷한다."""
    cleaned = host.strip()
    if cleaned.startswith("[") and cleaned.endswith("]"):
        cleaned = cleaned[1:-1]

    if cleaned in ("", "0.0.0.0"):
        connect_host = "127.0.0.1"
    elif cleaned == "::":
        connect_host = "::1"
    else:
        connect_host = cleaned

    normalized_path = path if (not path or path.startswith("/")) else f"/{path}"

    try:
        ip_obj = ipaddress.ip_address(connect_host)
        if isinstance(ip_obj, ipaddress.IPv6Address):
            return f"http://[{connect_host}]:{port}{normalized_path}"
    except ValueError:
        if ":" in connect_host:
            return f"http://[{connect_host}]:{port}{normalized_path}"

    return f"http://{connect_host}:{port}{normalized_path}"


def normalize_url(url: str, *, field_name: str = "URL") -> str:
    """URL의 앞뒤 공백과 끝 슬래시를 제거하고 http/https 형식을 검증한다."""
    cleaned = url.strip().rstrip("/")
    if not cleaned:
        raise ConfigError(f"{field_name} 값이 비어 있습니다.")

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(
            f"{field_name} 형식이 올바르지 않습니다: '{url}' "
            "(http:// 또는 https://로 시작하는 전체 URL을 입력하세요)"
        )
    return cleaned


def _dedupe_str_list(items: list[str] | tuple[str, ...]) -> list[str]:
    """문자열 목록의 공백·빈 항목·중복을 순서를 유지하며 제거한다."""
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        cleaned = str(item).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def parse_csv_items(raw: str | None) -> list[str]:
    """쉼표 구분 문자열을 정리된 문자열 리스트로 변환한다."""
    if not raw:
        return []
    return _dedupe_str_list(raw.split(","))


def _require_str(
    section: dict[str, Any],
    key: str,
    *,
    section_name: str,
    default: str = "",
) -> str:
    """딕셔너리 값이 문자열인지 엄격하게 검증한다."""
    if key not in section:
        return default
    value = section[key]
    if not isinstance(value, str):
        raise ConfigError(
            f"[{section_name}].{key} 값은 문자열이어야 합니다: {value!r}"
        )
    return value


def _require_bool(
    section: dict[str, Any],
    key: str,
    *,
    section_name: str,
    default: bool,
) -> bool:
    """딕셔너리 값이 불리언인지 엄격하게 검증한다."""
    if key not in section:
        return default
    value = section[key]
    if not isinstance(value, bool):
        raise ConfigError(
            f"[{section_name}].{key} 값은 불리언(true/false)이어야 합니다: {value!r}"
        )
    return value


def _require_str_list(
    section: dict[str, Any],
    key: str,
    *,
    section_name: str,
) -> list[str]:
    """딕셔너리 값이 문자열 리스트인지 엄격하게 검증한다."""
    if key not in section:
        return []
    value = section[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(
            f"[{section_name}].{key} 값은 문자열 배열(list[str])이어야 합니다: {value!r}"
        )
    return list(value)


@dataclass
class AtlassianConfig:
    """Atlassian 사이트 및 프로젝트/스페이스 필터 설정."""

    site_url: str
    confluence_url: str = ""
    jira_url: str = ""
    jira_projects: list[str] = field(default_factory=list)
    confluence_spaces: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.site_url = normalize_url(self.site_url, field_name="site_url")
        if self.confluence_url.strip():
            self.confluence_url = normalize_url(
                self.confluence_url, field_name="confluence_url"
            )
        else:
            self.confluence_url = f"{self.site_url}/wiki"

        if self.jira_url.strip():
            self.jira_url = normalize_url(self.jira_url, field_name="jira_url")
        else:
            self.jira_url = self.site_url

        self.jira_projects = _dedupe_str_list(self.jira_projects)
        self.confluence_spaces = _dedupe_str_list(self.confluence_spaces)


@dataclass
class OAuthConfig:
    """Atlassian OAuth 3LO 앱 설정."""

    client_id: str
    cloud_id: str = ""
    redirect_uri: str = DEFAULT_REDIRECT_URI
    scope_override: str = ""

    def __post_init__(self) -> None:
        self.client_id = self.client_id.strip()
        if not self.client_id:
            raise ConfigError("oauth.client_id 값이 비어 있습니다.")

        self.cloud_id = self.cloud_id.strip()
        redirect = self.redirect_uri.strip() or DEFAULT_REDIRECT_URI
        self.redirect_uri = normalize_url(redirect, field_name="redirect_uri")
        self.scope_override = " ".join(self.scope_override.split())


@dataclass
class ServerConfig:
    """로컬 MCP 서버 실행 설정."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    profile: str = DEFAULT_PROFILE
    allow_global_cred_fallback: bool = True
    use_system_truststore: bool = True
    ca_bundle: str = ""
    extra_tools: list[str] = field(default_factory=list)
    disabled_tools: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.host = self.host.strip() or DEFAULT_HOST

        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise ConfigError(f"server.port는 정수여야 합니다: {self.port!r}")
        if not (1 <= self.port <= 65535):
            raise ConfigError(
                f"server.port는 1~65535 범위여야 합니다: {self.port}"
            )

        if not isinstance(self.allow_global_cred_fallback, bool):
            raise ConfigError(
                "server.allow_global_cred_fallback 값은 불리언이어야 합니다."
            )
        if not isinstance(self.use_system_truststore, bool):
            raise ConfigError(
                "server.use_system_truststore 값은 불리언이어야 합니다."
            )

        # 비루프백 인터페이스에 전역 자격 증명 폴백을 켜면 외부에 인증된 MCP가 노출된다.
        if self.allow_global_cred_fallback and not is_loopback_host(self.host):
            raise ConfigError(
                f"보안 정책 위반: 비루프백 호스트('{self.host}')에서는 "
                "allow_global_cred_fallback=true를 사용할 수 없습니다. "
                "로컬 전용 바인딩(127.0.0.1, localhost, ::1)을 사용하세요."
            )

        try:
            self.profile = validate_profile(self.profile)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc

        self.ca_bundle = self.ca_bundle.strip()
        self.extra_tools = _dedupe_str_list(self.extra_tools)
        self.disabled_tools = _dedupe_str_list(self.disabled_tools)


@dataclass
class AppConfig:
    """atlassian-local-mcp 최상위 설정 객체."""

    atlassian: AtlassianConfig
    oauth: OAuthConfig
    server: ServerConfig = field(default_factory=ServerConfig)

    def to_dict(self) -> dict[str, Any]:
        """TOML 직렬화용 딕셔너리로 변환한다."""
        atlassian_dict: dict[str, Any] = {
            "site_url": self.atlassian.site_url,
            "confluence_url": self.atlassian.confluence_url,
            "jira_url": self.atlassian.jira_url,
            "jira_projects": list(self.atlassian.jira_projects),
            "confluence_spaces": list(self.atlassian.confluence_spaces),
        }

        oauth_dict: dict[str, Any] = {
            "client_id": self.oauth.client_id,
            "cloud_id": self.oauth.cloud_id,
            "redirect_uri": self.oauth.redirect_uri,
        }
        if self.oauth.scope_override:
            oauth_dict["scope_override"] = self.oauth.scope_override

        server_dict: dict[str, Any] = {
            "host": self.server.host,
            "port": self.server.port,
            "profile": self.server.profile,
            "allow_global_cred_fallback": self.server.allow_global_cred_fallback,
            "use_system_truststore": self.server.use_system_truststore,
        }
        if self.server.ca_bundle:
            server_dict["ca_bundle"] = self.server.ca_bundle
        if self.server.extra_tools:
            server_dict["extra_tools"] = list(self.server.extra_tools)
        if self.server.disabled_tools:
            server_dict["disabled_tools"] = list(self.server.disabled_tools)

        return {
            "atlassian": atlassian_dict,
            "oauth": oauth_dict,
            "server": server_dict,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppConfig:
        """TOML 파싱 결과 딕셔너리에서 AppConfig를 생성·엄격 검증한다."""
        if not isinstance(data, dict):
            raise ConfigError("설정 파일 최상위 구조가 올바르지 않습니다.")

        atlassian_raw = data.get("atlassian")
        oauth_raw = data.get("oauth")
        server_raw = data.get("server", {})

        if not isinstance(atlassian_raw, dict):
            raise ConfigError("[atlassian] 섹션이 누락되었거나 형식이 잘못되었습니다.")
        if not isinstance(oauth_raw, dict):
            raise ConfigError("[oauth] 섹션이 누락되었거나 형식이 잘못되었습니다.")
        if not isinstance(server_raw, dict):
            raise ConfigError("[server] 섹션 형식이 잘못되었습니다.")

        atlassian_cfg = AtlassianConfig(
            site_url=_require_str(atlassian_raw, "site_url", section_name="atlassian"),
            confluence_url=_require_str(
                atlassian_raw, "confluence_url", section_name="atlassian"
            ),
            jira_url=_require_str(atlassian_raw, "jira_url", section_name="atlassian"),
            jira_projects=_require_str_list(
                atlassian_raw, "jira_projects", section_name="atlassian"
            ),
            confluence_spaces=_require_str_list(
                atlassian_raw, "confluence_spaces", section_name="atlassian"
            ),
        )

        oauth_cfg = OAuthConfig(
            client_id=_require_str(oauth_raw, "client_id", section_name="oauth"),
            cloud_id=_require_str(oauth_raw, "cloud_id", section_name="oauth"),
            redirect_uri=_require_str(
                oauth_raw,
                "redirect_uri",
                section_name="oauth",
                default=DEFAULT_REDIRECT_URI,
            ),
            scope_override=_require_str(
                oauth_raw, "scope_override", section_name="oauth"
            ),
        )

        server_cfg = ServerConfig(
            host=_require_str(
                server_raw, "host", section_name="server", default=DEFAULT_HOST
            ),
            port=server_raw.get("port", DEFAULT_PORT),
            profile=_require_str(
                server_raw, "profile", section_name="server", default=DEFAULT_PROFILE
            ),
            allow_global_cred_fallback=_require_bool(
                server_raw,
                "allow_global_cred_fallback",
                section_name="server",
                default=True,
            ),
            use_system_truststore=_require_bool(
                server_raw,
                "use_system_truststore",
                section_name="server",
                default=True,
            ),
            ca_bundle=_require_str(server_raw, "ca_bundle", section_name="server"),
            extra_tools=_require_str_list(
                server_raw, "extra_tools", section_name="server"
            ),
            disabled_tools=_require_str_list(
                server_raw, "disabled_tools", section_name="server"
            ),
        )

        return cls(atlassian=atlassian_cfg, oauth=oauth_cfg, server=server_cfg)


def load_config(path: Path | None = None) -> AppConfig:
    """config.toml을 읽어 AppConfig로 반환한다."""
    target = path if path is not None else get_config_path()
    if not target.exists():
        raise ConfigNotFoundError(
            f"설정 파일을 찾을 수 없습니다: {target}\n"
            "먼저 'atlassian-local-mcp init' 명령으로 초기 설정을 진행하세요."
        )

    try:
        raw_text = target.read_text(encoding="utf-8")
        parsed = tomllib.loads(raw_text)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(
            f"설정 파일을 읽는 중 오류가 발생했습니다 ({target}): {exc}"
        ) from exc

    return AppConfig.from_dict(parsed)


def save_config(cfg: AppConfig, path: Path | None = None) -> Path:
    """AppConfig를 config.toml로 저장하고 POSIX 환경에서는 0o600 권한을 적용한다."""
    target = path if path is not None else get_config_path()
    target.parent.mkdir(parents=True, exist_ok=True)

    toml_content = tomli_w.dumps(cfg.to_dict())
    target.write_text(toml_content, encoding="utf-8")

    # POSIX 환경에서만 소유자 전용 읽기/쓰기 권한 적용 (Windows에서는 무시)
    if os.name != "nt":
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass

    return target
