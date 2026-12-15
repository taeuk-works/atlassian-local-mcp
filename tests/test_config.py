"""config 모듈 단위 테스트."""

from __future__ import annotations

import os
import stat
from pathlib import Path

import pytest

from atlassian_local_mcp.config import (
    CONFIG_ENV_VAR,
    AppConfig,
    AtlassianConfig,
    ConfigError,
    ConfigNotFoundError,
    OAuthConfig,
    ServerConfig,
    format_http_url,
    get_config_path,
    is_loopback_host,
    load_config,
    save_config,
)


def test_toml_round_trip_and_url_normalization(tmp_path: Path) -> None:
    """TOML 저장·로드 round-trip, ca_bundle, URL 자동 정규화/도출을 검증한다."""
    cfg_path = tmp_path / "nested" / "config.toml"
    original = AppConfig(
        atlassian=AtlassianConfig(
            site_url="https://example.atlassian.net///",
            jira_projects=["PROJ1", " PROJ2 ", "PROJ1", ""],
            confluence_spaces=["DOCS", "ENG"],
        ),
        oauth=OAuthConfig(
            client_id="  demo-client-id  ",
            cloud_id="demo-cloud-id",
            redirect_uri="http://localhost:8080/callback/",
        ),
        server=ServerConfig(
            host="127.0.0.1",
            port=9872,
            profile="readonly",
            allow_global_cred_fallback=True,
            use_system_truststore=False,
            ca_bundle="/etc/ssl/custom-ca.pem",
        ),
    )

    assert original.atlassian.site_url == "https://example.atlassian.net"
    assert original.atlassian.confluence_url == "https://example.atlassian.net/wiki"
    assert original.atlassian.jira_url == "https://example.atlassian.net"
    assert original.atlassian.jira_projects == ["PROJ1", "PROJ2"]
    assert original.oauth.client_id == "demo-client-id"
    assert original.oauth.redirect_uri == "http://localhost:8080/callback"
    assert original.server.ca_bundle == "/etc/ssl/custom-ca.pem"

    saved = save_config(original, cfg_path)
    assert saved == cfg_path
    assert cfg_path.is_file()

    if os.name != "nt":
        mode = stat.S_IMODE(cfg_path.stat().st_mode)
        assert mode == 0o600

    loaded = load_config(cfg_path)
    assert loaded == original


@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.0.0.5", True),
        ("localhost", True),
        ("LOCALHOST", True),
        ("::1", True),
        ("[::1]", True),
        ("0.0.0.0", False),
        ("::", False),
        ("192.168.1.10", False),
        ("example.com", False),
        ("", False),
    ],
)
def test_is_loopback_host(host: str, expected: bool) -> None:
    """루프백 호스트 판별이 IPv4/IPv6/localhost/비루프백을 정확히 구분하는지 검증한다."""
    assert is_loopback_host(host) is expected


@pytest.mark.parametrize(
    ("host", "port", "path", "expected"),
    [
        ("127.0.0.1", 47871, "/mcp", "http://127.0.0.1:47871/mcp"),
        ("0.0.0.0", 47871, "/mcp", "http://127.0.0.1:47871/mcp"),
        ("::1", 47871, "/mcp", "http://[::1]:47871/mcp"),
        ("[::1]", 47871, "/mcp", "http://[::1]:47871/mcp"),
        ("::", 47871, "/mcp", "http://[::1]:47871/mcp"),
        ("localhost", 8080, "mcp", "http://localhost:8080/mcp"),
    ],
)
def test_format_http_url(host: str, port: int, path: str, expected: str) -> None:
    """IPv6 브래킷 포함 HTTP URL 포맷팅을 검증한다."""
    assert format_http_url(host, port, path) == expected


def test_non_loopback_host_with_global_fallback_blocked() -> None:
    """비루프백 호스트와 allow_global_cred_fallback=True 조합을 차단하는지 검증한다."""
    with pytest.raises(ConfigError, match="보안 정책 위반"):
        ServerConfig(host="0.0.0.0", allow_global_cred_fallback=True)

    with pytest.raises(ConfigError, match="보안 정책 위반"):
        ServerConfig(host="192.168.0.10", allow_global_cred_fallback=True)

    # 전역 폴백이 비활성화된 경우는 허용
    cfg = ServerConfig(host="0.0.0.0", allow_global_cred_fallback=False)
    assert cfg.host == "0.0.0.0"

    # IPv6 루프백 + 전역 폴백은 허용
    ipv6_cfg = ServerConfig(host="::1", allow_global_cred_fallback=True)
    assert ipv6_cfg.host == "::1"


@pytest.mark.parametrize(
    "bad_data",
    [
        {
            "atlassian": {"site_url": "https://example.atlassian.net"},
            "oauth": {"client_id": "demo"},
            "server": {"allow_global_cred_fallback": "false"},
        },
        {
            "atlassian": {"site_url": "https://example.atlassian.net"},
            "oauth": {"client_id": "demo"},
            "server": {"use_system_truststore": 1},
        },
        {
            "atlassian": {
                "site_url": "https://example.atlassian.net",
                "jira_projects": "DEMO",
            },
            "oauth": {"client_id": "demo"},
        },
        {
            "atlassian": {
                "site_url": "https://example.atlassian.net",
                "confluence_spaces": [123],
            },
            "oauth": {"client_id": "demo"},
        },
        {
            "atlassian": {"site_url": "https://example.atlassian.net"},
            "oauth": {"client_id": "demo"},
            "server": {"extra_tools": "jira_search"},
        },
    ],
)
def test_from_dict_strict_type_validation(bad_data: dict[str, object]) -> None:
    """from_dict가 잘못된 bool/list[str] 타입을 조용히 변환하지 않고 거부하는지 검증한다."""
    with pytest.raises(ConfigError):
        AppConfig.from_dict(bad_data)


@pytest.mark.parametrize("bad_port", [0, -1, 65536, 99999, True])
def test_invalid_port_rejected(bad_port: object) -> None:
    """유효 범위 밖 또는 bool 포트를 거부하는지 검증한다."""
    with pytest.raises(ConfigError):
        ServerConfig(port=bad_port)  # type: ignore[arg-type]


def test_invalid_profile_rejected() -> None:
    """잘못된 프로파일 이름을 거부하는지 검증한다."""
    with pytest.raises(ConfigError, match="지원하지 않는 프로파일"):
        ServerConfig(profile="superuser")


@pytest.mark.parametrize("bad_url", ["", "example.atlassian.net", "ftp://example.com"])
def test_invalid_site_url_rejected(bad_url: str) -> None:
    """잘못된 URL 형식을 거부하는지 검증한다."""
    with pytest.raises(ConfigError):
        AtlassianConfig(site_url=bad_url)


def test_config_path_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """ATLASSIAN_LOCAL_MCP_CONFIG 환경변수 경로 오버라이드를 검증한다."""
    custom_path = tmp_path / "custom-config.toml"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(custom_path))
    assert get_config_path() == custom_path


def test_load_missing_config_raises_not_found(tmp_path: Path) -> None:
    """존재하지 않는 설정 파일 로드 시 ConfigNotFoundError가 발생하는지 검증한다."""
    with pytest.raises(ConfigNotFoundError):
        load_config(tmp_path / "missing.toml")
