"""runner 모듈 단위 테스트."""

from __future__ import annotations

import json
import signal
import ssl
import subprocess
from pathlib import Path
from typing import Any, Self

import pytest

from atlassian_local_mcp.config import (
    AppConfig,
    AtlassianConfig,
    ConfigError,
    OAuthConfig,
    ServerConfig,
)
from atlassian_local_mcp.presets import get_scopes_string, get_tools_csv
from atlassian_local_mcp.runner import (
    MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE,
    build_env,
    discover_cloud_id_from_token_file,
    fetch_accessible_resources,
    load_oauth_token_data,
    match_cloud_id_for_site,
    resolve_and_save_cloud_id,
    run_server,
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
            host=str(overrides.get("host", "127.0.0.1")),
            profile=str(overrides.get("profile", "standard")),
            allow_global_cred_fallback=bool(
                overrides.get("allow_global_cred_fallback", True)
            ),
            use_system_truststore=bool(overrides.get("use_system_truststore", True)),
            ca_bundle=str(overrides.get("ca_bundle", "")),
        ),
    )


def test_build_env_http_standard_and_optional_omission() -> None:
    """HTTP + standard 모드 환경변수 구성, UTF-8/unbuffered 기본값 및 빈 필터 생략을 검증한다."""
    cfg = _sample_config(ca_bundle="/etc/ssl/corp-ca.pem")
    stale_base = {
        "ATLASSIAN_OAUTH_CLOUD_ID": "stale-cloud",
        "JIRA_PROJECTS_FILTER": "STALE",
        "CONFLUENCE_SPACES_FILTER": "STALE",
    }
    env = build_env(cfg, "demo-secret", stdio=False, base_env=stale_base)

    assert env["PYTHONUNBUFFERED"] == "1"
    assert env["PYTHONIOENCODING"] == "utf-8"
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
    assert env["SSL_CERT_FILE"] == "/etc/ssl/corp-ca.pem"
    assert env["REQUESTS_CA_BUNDLE"] == "/etc/ssl/corp-ca.pem"

    assert "ATLASSIAN_OAUTH_CLOUD_ID" not in env
    assert "JIRA_PROJECTS_FILTER" not in env
    assert "CONFLUENCE_SPACES_FILTER" not in env


def test_build_env_blocks_mutated_non_loopback_with_fallback() -> None:
    """런타임에 host가 비루프백으로 변조된 경우에도 build_env가 차단하는지 검증한다."""
    cfg = _sample_config()
    cfg.server.host = "0.0.0.0"

    with pytest.raises(ConfigError, match="보안 정책 위반"):
        build_env(cfg, "demo-secret", stdio=False, base_env={})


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


def test_discover_cloud_id_from_token_file_and_keyring_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """토큰 파일 우선 조회 및 파일 미존재 시 keyring 폴백을 검증한다."""
    token_file = tmp_path / "oauth-demo-client-123.json"
    token_file.write_text(
        json.dumps({"access_token": "tok", "cloud_id": "cloud-abc-999"}),
        encoding="utf-8",
    )
    assert (
        discover_cloud_id_from_token_file("demo-client-123", token_path=token_file)
        == "cloud-abc-999"
    )

    # 파일이 없을 때 keyring 폴백
    def fake_get_password(service: str, username: str) -> str | None:
        if service == MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE and username == "oauth-demo-client-123":
            return json.dumps({"access_token": "kr-tok", "cloud_id": "cloud-from-keyring"})
        return None

    monkeypatch.setattr("atlassian_local_mcp.runner.keyring.get_password", fake_get_password)
    missing_file = tmp_path / "missing.json"
    data, source = load_oauth_token_data(
        "demo-client-123",
        token_path=missing_file,
        allow_keyring=True,
    )
    assert data is not None
    assert data["cloud_id"] == "cloud-from-keyring"
    assert "keyring" in source
    assert (
        discover_cloud_id_from_token_file(
            "demo-client-123",
            token_path=missing_file,
            allow_keyring=True,
        )
        == "cloud-from-keyring"
    )


def test_match_cloud_id_and_resolve_via_api(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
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

    captured: dict[str, Any] = {}

    def fake_fetch(
        access_token: str,
        *,
        use_system_truststore: bool = True,
        ca_bundle: str = "",
    ) -> list[dict[str, Any]]:
        captured["token"] = access_token
        captured["truststore"] = use_system_truststore
        captured["ca_bundle"] = ca_bundle
        return resources

    monkeypatch.setattr("atlassian_local_mcp.runner.fetch_accessible_resources", fake_fetch)

    cfg = _sample_config(ca_bundle="/etc/ssl/custom.pem")
    found = resolve_and_save_cloud_id(cfg, config_path=cfg_path, token_path=token_path)
    assert found == "matched-cloud-42"
    assert captured == {
        "token": "valid-access-token",
        "truststore": True,
        "ca_bundle": "/etc/ssl/custom.pem",
    }
    assert cfg.oauth.cloud_id == "matched-cloud-42"
    assert 'cloud_id = "matched-cloud-42"' in cfg_path.read_text(encoding="utf-8")


def test_fetch_accessible_resources_passes_ssl_context(monkeypatch: pytest.MonkeyPatch) -> None:
    """fetch_accessible_resources가 SSLContext를 urlopen에 전달하는지 검증한다."""
    recorded: dict[str, Any] = {}

    class DummyResp:
        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps([{"id": "c1", "url": "https://example.atlassian.net"}]).encode()

    def fake_urlopen(req: Any, timeout: float = 10.0, context: Any = None) -> DummyResp:
        recorded["url"] = req.full_url
        recorded["auth"] = req.get_header("Authorization")
        recorded["context"] = context
        return DummyResp()

    monkeypatch.setattr("atlassian_local_mcp.runner.urlopen", fake_urlopen)
    result = fetch_accessible_resources("my-token", use_system_truststore=False)
    assert len(result) == 1
    assert recorded["auth"] == "Bearer my-token"
    assert isinstance(recorded["context"], ssl.SSLContext)


def test_run_server_popen_sigterm_forwarding_and_windows_flags(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """run_server가 Popen + Windows creationflags/DEVNULL 및 SIGTERM 전달·kill 폴백을 수행하는지 검증한다."""
    cfg = _sample_config()
    monkeypatch.setattr("atlassian_local_mcp.runner.get_client_secret", lambda _cid: "secret")
    monkeypatch.setattr(
        "atlassian_local_mcp.runner.find_mcp_atlassian_executable",
        lambda: Path("/opt/venv/bin/mcp-atlassian"),
    )
    monkeypatch.setattr(
        "atlassian_local_mcp.runner.get_attachments_dir",
        lambda: tmp_path / "files",
    )

    # 1) Windows HTTP 모드 플래그 확인
    captured_popen: dict[str, Any] = {}

    class NormalProc:
        returncode = 0

        def poll(self) -> int | None:
            return 0

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def terminate(self) -> None:
            pass

        def kill(self) -> None:
            pass

    def fake_popen_win(cmd: list[str], **kwargs: Any) -> NormalProc:
        captured_popen["cmd"] = cmd
        captured_popen["kwargs"] = kwargs
        return NormalProc()

    monkeypatch.setattr("atlassian_local_mcp.runner.sys.platform", "win32")
    monkeypatch.setattr("atlassian_local_mcp.runner.subprocess.CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr("atlassian_local_mcp.runner.subprocess.Popen", fake_popen_win)

    log_file = tmp_path / "server.log"
    rc = run_server(cfg, stdio=False, log_file=log_file)
    assert rc == 0
    assert captured_popen["kwargs"]["creationflags"] == 0x08000000
    assert captured_popen["kwargs"]["stdin"] == subprocess.DEVNULL
    assert captured_popen["kwargs"]["stderr"] == subprocess.STDOUT
    assert log_file.exists()

    # 2) SIGTERM 수신 시 terminate() 호출 후 미종료 시 kill() 폴백 및 핸들러 복원 확인
    events: list[str] = []
    registered_handlers: dict[int, Any] = {}
    orig_sigterm = signal.getsignal(signal.SIGTERM)

    class StubbornProc:
        def __init__(self) -> None:
            self.returncode: int | None = None
            self.wait_calls = 0

        def poll(self) -> int | None:
            return self.returncode

        def terminate(self) -> None:
            events.append("terminate")

        def kill(self) -> None:
            events.append("kill")
            self.returncode = -9

        def wait(self, timeout: float | None = None) -> int:
            self.wait_calls += 1
            if self.wait_calls == 1:
                # 첫 대기 시 등록된 SIGTERM 핸들러 트리거 시뮬레이션
                handler = registered_handlers.get(signal.SIGTERM)
                if callable(handler):
                    handler(signal.SIGTERM, None)
                raise subprocess.TimeoutExpired(cmd=["mcp"], timeout=0.5)
            if self.wait_calls == 2:
                # graceful shutdown 대기 타임아웃 -> kill 유발
                raise subprocess.TimeoutExpired(cmd=["mcp"], timeout=0.1)
            return self.returncode if self.returncode is not None else 0

    def spy_signal(sig: int, handler: Any) -> Any:
        prev = registered_handlers.get(sig, orig_sigterm)
        registered_handlers[sig] = handler
        return prev

    monkeypatch.setattr("atlassian_local_mcp.runner.sys.platform", "darwin")
    monkeypatch.setattr("atlassian_local_mcp.runner.signal.signal", spy_signal)
    monkeypatch.setattr(
        "atlassian_local_mcp.runner.subprocess.Popen",
        lambda cmd, **kwargs: StubbornProc(),
    )

    rc_sig = run_server(cfg, stdio=False, shutdown_timeout=0.1)
    assert rc_sig == 0
    assert "terminate" in events
    assert "kill" in events
    assert registered_handlers[signal.SIGTERM] == orig_sigterm
