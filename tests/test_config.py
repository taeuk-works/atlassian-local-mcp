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
    get_config_path,
    load_config,
    save_config,
)


def test_toml_round_trip_and_url_normalization(tmp_path: Path) -> None:
    """TOML 저장·로드 round-trip 및 URL 자동 정규화/도출을 검증한다."""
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
        ),
    )

    assert original.atlassian.site_url == "https://example.atlassian.net"
    assert original.atlassian.confluence_url == "https://example.atlassian.net/wiki"
    assert original.atlassian.jira_url == "https://example.atlassian.net"
    assert original.atlassian.jira_projects == ["PROJ1", "PROJ2"]
    assert original.oauth.client_id == "demo-client-id"
    assert original.oauth.redirect_uri == "http://localhost:8080/callback"

    saved = save_config(original, cfg_path)
    assert saved == cfg_path
    assert cfg_path.is_file()

    if os.name != "nt":
        mode = stat.S_IMODE(cfg_path.stat().st_mode)
        assert mode == 0o600

    loaded = load_config(cfg_path)
    assert loaded == original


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
