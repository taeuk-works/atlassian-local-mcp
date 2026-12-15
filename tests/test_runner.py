"""runner 모듈 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path

from atlassian_local_mcp.config import (
    AppConfig,
    AtlassianConfig,
    OAuthConfig,
    ServerConfig,
)
from atlassian_local_mcp.presets import get_scopes_string, get_tools_csv
from atlassian_local_mcp.runner import (
    build_env,
    discover_cloud_id_from_token_file,
    match_cloud_id_for_site,
    resolve_and_save_cloud_id,
)


def _sample_config(**overrides: object) -> AppConfig:
    """테스트용 기본 AppConfig를 생성한다."""
    return AppConfig(
        atlassian=AtlassianConfig(
            site_url="https://example.atlassian.net",
            jira_projects=list(overrides.get("jira_projects", [])),  # type: ignore[arg-type]
            confluence_spaces=list(overrides.get("confluence_spaces", [])),  # type: ignore[arg-type]
        ),
        oauth=OAuthConfig(
            client_id="demo-client-123",
            cloud_id=str(overrides.get("cloud_id", "")),
        ),
        server=ServerConfig(
            profile=str(overrides.get("profile", "standard")),
            allow_global_cred_fallback=bool(
                overrides.get("allow_global_cred_fallback", True)
            ),
            use_system_truststore=bool(overrides.get("use_system_truststore", True)),
        ),
    )


def test_build_env_http_standard_and_optional_omission() -> None:
    """HTTP + standard 모드 환경변수 구성 및 빈 선택 필터 생략을 검증한다."""
    cfg = _sample_config()
    stale_base = {
        "ATLASSIAN_OAUTH_CLOUD_ID": "stale-cloud",
        "JIRA_PROJECTS_FILTER": "STALE",
        "CONFLUENCE_SPACES_FILTER": "STALE",
    }
    env = build_env(cfg, "demo-secret", stdio=False, base_env=stale_base)

    assert env["ATLASSIAN_OAUTH_CLIENT_ID"] == "demo-client-123"
    assert env["ATLASSIAN_OAUTH_CLIENT_SECRET"] == "demo-secret"
    assert env["ATLASSIAN_OAUTH_REDIRECT_URI"] == "http://localhost:8080/callback"
    assert env["ATLASSIAN_OAUTH_SCOPE"] == get_scopes_string("standard")
    assert env["CONFLUENCE_URL"] == "https://example.atlassian.net/wiki"
    assert env["JIRA_URL"] == "https://example.atlassian.net"
    assert env["READ_ONLY_MODE"] == "false"
    assert env["ENABLED_TOOLS"] == get_tools_csv("standard")
    assert env["ALLOW_GLOBAL_CRED_FALLBACK"] == "true"
    assert env["MCP_ATLASSIAN_USE_SYSTEM_TRUSTSTORE"] == "true"

    assert "ATLASSIAN_OAUTH_CLOUD_ID" not in env
    assert "JIRA_PROJECTS_FILTER" not in env
    assert "CONFLUENCE_SPACES_FILTER" not in env


def test_build_env_stdio_readonly_with_filters() -> None:
    """stdio + readonly 모드 및 선택 필터 설정을 검증한다."""
    cfg = _sample_config(
        profile="readonly",
        cloud_id="cloud-uuid-001",
        jira_projects=["DEMO", "OPS"],
        confluence_spaces=["DOCS"],
        use_system_truststore=False,
    )
    env = build_env(
        cfg,
        "demo-secret",
        stdio=True,
        base_env={"ALLOW_GLOBAL_CRED_FALLBACK": "true"},
    )

    assert env["READ_ONLY_MODE"] == "true"
    assert env["ENABLED_TOOLS"] == get_tools_csv("readonly")
    assert env["ATLASSIAN_OAUTH_SCOPE"] == get_scopes_string("readonly")
    assert env["ATLASSIAN_OAUTH_CLOUD_ID"] == "cloud-uuid-001"
    assert env["JIRA_PROJECTS_FILTER"] == "DEMO,OPS"
    assert env["CONFLUENCE_SPACES_FILTER"] == "DOCS"
    assert env["MCP_ATLASSIAN_USE_SYSTEM_TRUSTSTORE"] == "false"
    assert "ALLOW_GLOBAL_CRED_FALLBACK" not in env


def test_discover_cloud_id_from_token_file(tmp_path: Path) -> None:
    """토큰 JSON 파일에서 cloud_id를 추출하고 누락 시 None을 반환하는지 검증한다."""
    token_file = tmp_path / "oauth-demo-client-123.json"
    token_file.write_text(
        json.dumps({"access_token": "tok", "cloud_id": "cloud-abc-999"}),
        encoding="utf-8",
    )
    assert discover_cloud_id_from_token_file("demo-client-123", token_path=token_file) == "cloud-abc-999"

    empty_file = tmp_path / "oauth-empty.json"
    empty_file.write_text(json.dumps({"access_token": "tok"}), encoding="utf-8")
    assert discover_cloud_id_from_token_file("demo-client-123", token_path=empty_file) is None


def test_match_cloud_id_and_resolve_via_api(monkeypatch, tmp_path: Path) -> None:
    """토큰 파일에 cloud_id가 없을 때 accessible-resources API 매칭 후 config 저장을 검증한다."""
    cfg_path = tmp_path / "config.toml"
    token_path = tmp_path / "oauth-demo-client-123.json"
    token_path.write_text(
        json.dumps({"access_token": "valid-access-token"}),
        encoding="utf-8",
    )

    resources = [
        {"id": "other-cloud", "url": "https://other.atlassian.net"},
        {"id": "matched-cloud-42", "url": "https://example.atlassian.net/"},
    ]
    assert match_cloud_id_for_site(resources, "https://example.atlassian.net") == "matched-cloud-42"

    monkeypatch.setattr(
        "atlassian_local_mcp.runner.fetch_accessible_resources",
        lambda access_token: resources,
    )

    cfg = _sample_config()
    found = resolve_and_save_cloud_id(cfg, config_path=cfg_path, token_path=token_path)
    assert found == "matched-cloud-42"
    assert cfg.oauth.cloud_id == "matched-cloud-42"
    assert cfg_path.is_file()
    assert 'cloud_id = "matched-cloud-42"' in cfg_path.read_text(encoding="utf-8")
