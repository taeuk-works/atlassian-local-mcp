"""cli 모듈 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from atlassian_local_mcp.cli import main
from atlassian_local_mcp.config import (
    CONFIG_ENV_VAR,
    AppConfig,
    AtlassianConfig,
    OAuthConfig,
    ServerConfig,
    load_config,
    save_config,
)
from atlassian_local_mcp.doctor import CheckResult
from atlassian_local_mcp.presets import get_scopes_for_profile
from atlassian_local_mcp.service import ServiceManager, ServiceStatus


def test_scopes_command_standard_and_readonly() -> None:
    """scopes 커맨드가 프로파일별 스코프 개수와 문자열을 올바르게 출력하는지 검증한다."""
    runner = CliRunner()

    res_std = runner.invoke(main, ["scopes", "--profile", "standard"])
    assert res_std.exit_code == 0
    assert "총 25개" in res_std.output
    assert "write:page:confluence" in res_std.output

    res_ro = runner.invoke(main, ["scopes", "--profile", "readonly", "--raw"])
    assert res_ro.exit_code == 0
    raw_scopes = res_ro.output.strip().split()
    assert len(raw_scopes) == 17
    assert tuple(raw_scopes) == get_scopes_for_profile("readonly")


def test_client_config_command_all_clients_and_ipv6(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """client-config 커맨드가 4개 클라이언트 형식과 IPv6 호스트 URL을 정상 출력하는지 검증한다."""
    runner = CliRunner()

    res_generic = runner.invoke(main, ["client-config", "--client", "generic", "--port", "9875"])
    assert res_generic.exit_code == 0
    parsed = json.loads(res_generic.output)
    assert parsed["mcpServers"]["atlassian"]["url"] == "http://127.0.0.1:9875/mcp"

    res_claude = runner.invoke(main, ["client-config", "--client", "claude", "--port", "9875"])
    assert res_claude.exit_code == 0
    assert "claude mcp add --transport http atlassian http://127.0.0.1:9875/mcp" in res_claude.output

    res_agy = runner.invoke(main, ["client-config", "--client", "antigravity", "--port", "9875"])
    assert res_agy.exit_code == 0
    assert '"serverUrl": "http://127.0.0.1:9875/mcp"' in res_agy.output

    res_codex = runner.invoke(main, ["client-config", "--client", "codex", "--port", "9875"])
    assert res_codex.exit_code == 0
    assert "[mcp_servers.atlassian]" in res_codex.output
    assert 'url = "http://127.0.0.1:9875/mcp"' in res_codex.output

    # IPv6 루프백 설정 시 http://[::1]:47871/mcp 포맷 확인
    cfg_path = tmp_path / "ipv6.toml"
    save_config(
        AppConfig(
            atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
            oauth=OAuthConfig(client_id="demo-client"),
            server=ServerConfig(host="::1", port=47871),
        ),
        cfg_path,
    )
    monkeypatch.setenv(CONFIG_ENV_VAR, str(cfg_path))
    res_v6 = runner.invoke(main, ["client-config", "--client", "generic"])
    assert res_v6.exit_code == 0
    assert json.loads(res_v6.output)["mcpServers"]["atlassian"]["url"] == "http://[::1]:47871/mcp"


def test_init_non_interactive_envvar_and_preserves_existing_fields(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """init --non-interactive의 시크릿 환경변수 지원 및 재실행 시 기존 부가 필드 보존을 검증한다."""
    cfg_path = tmp_path / "config.toml"
    attachments_dir = tmp_path / "files"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(cfg_path))
    monkeypatch.setenv("ATLASSIAN_OAUTH_CLIENT_SECRET", "env-super-secret")
    monkeypatch.setattr("atlassian_local_mcp.cli.get_attachments_dir", lambda: attachments_dir)

    stored_secrets: dict[str, str] = {}
    monkeypatch.setattr(
        "atlassian_local_mcp.cli.set_client_secret",
        lambda cid, sec: stored_secrets.__setitem__(cid, sec),
    )

    # 기존 설정(cloud_id, extra_tools, disabled_tools, scope_override, ca_bundle 포함) 준비
    save_config(
        AppConfig(
            atlassian=AtlassianConfig(
                site_url="https://example.atlassian.net",
                jira_projects=["OLD"],
            ),
            oauth=OAuthConfig(
                client_id="demo-client-id",
                cloud_id="existing-cloud-uuid",
                scope_override="read:jira-work offline_access",
            ),
            server=ServerConfig(
                port=47871,
                profile="standard",
                ca_bundle="/etc/ssl/corp.pem",
                extra_tools=["custom_tool"],
                disabled_tools=["confluence_delete_page"],
            ),
        ),
        cfg_path,
    )

    runner = CliRunner()
    # --client-secret 생략(환경변수 사용), --cloud-id 생략(기존 값 보존 확인)
    result = runner.invoke(
        main,
        [
            "init",
            "--non-interactive",
            "--site-url",
            "https://example.atlassian.net/",
            "--client-id",
            "demo-client-id",
            "--jira-projects",
            "PROJ1,PROJ2",
            "--confluence-spaces",
            "DOCS",
            "--port",
            "9879",
            "--profile",
            "readonly",
        ],
    )

    assert result.exit_code == 0, result.output
    assert cfg_path.is_file()
    assert attachments_dir.is_dir()
    assert stored_secrets == {"demo-client-id": "env-super-secret"}

    cfg = load_config(cfg_path)
    assert cfg.atlassian.site_url == "https://example.atlassian.net"
    assert cfg.atlassian.jira_projects == ["PROJ1", "PROJ2"]
    assert cfg.atlassian.confluence_spaces == ["DOCS"]
    assert cfg.oauth.cloud_id == "existing-cloud-uuid"
    assert cfg.oauth.scope_override == "read:jira-work offline_access"
    assert cfg.server.port == 9879
    assert cfg.server.profile == "readonly"
    assert cfg.server.ca_bundle == "/etc/ssl/corp.pem"
    assert cfg.server.extra_tools == ["custom_tool"]
    assert cfg.server.disabled_tools == ["confluence_delete_page"]


def test_init_non_interactive_missing_required_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """--non-interactive 모드에서 필수 인자가 빠지면 오류로 종료하는지 검증한다."""
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "config.toml"))
    monkeypatch.delenv("ATLASSIAN_OAUTH_CLIENT_SECRET", raising=False)
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["init", "--non-interactive", "--site-url", "https://example.atlassian.net"],
    )
    assert result.exit_code != 0
    assert "--client-id" in result.output
    assert "--client-secret" in result.output


def test_auth_serve_service_logs_and_doctor_commands(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """auth, serve(--config 포함), service, logs, doctor CLI 커맨드 통합 동작을 검증한다."""
    cfg_path = tmp_path / "config.toml"
    log_path = tmp_path / "server.log"
    save_config(
        AppConfig(
            atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
            oauth=OAuthConfig(client_id="demo-client"),
            server=ServerConfig(port=9888),
        ),
        cfg_path,
    )
    monkeypatch.setenv(CONFIG_ENV_VAR, str(cfg_path))
    monkeypatch.setattr("atlassian_local_mcp.cli.get_log_file_path", lambda: log_path)

    runner = CliRunner()

    # 1) auth
    monkeypatch.setattr("atlassian_local_mcp.cli.run_oauth_setup", lambda _cfg: 0)
    monkeypatch.setattr(
        "atlassian_local_mcp.cli.resolve_and_save_cloud_id",
        lambda _cfg: "detected-cloud-99",
    )
    res_auth = runner.invoke(main, ["auth"])
    assert res_auth.exit_code == 0
    assert "detected-cloud-99" in res_auth.output

    # 2) serve --config (포트 충돌 시 차단, 정상 시 실행)
    monkeypatch.setattr("atlassian_local_mcp.cli.is_port_in_use", lambda _h, _p: True)
    res_busy = runner.invoke(main, ["serve", "--config", str(cfg_path)])
    assert res_busy.exit_code != 0
    assert "이미 사용 중" in res_busy.output

    served_cfg: dict[str, object] = {}
    monkeypatch.setattr("atlassian_local_mcp.cli.is_port_in_use", lambda _h, _p: False)
    monkeypatch.setattr(
        "atlassian_local_mcp.cli.run_server",
        lambda cfg, *, stdio=False, log_file=None: (
            served_cfg.update({"port": cfg.server.port, "stdio": stdio, "log_file": log_file})
            or 0
        ),
    )
    res_serve = runner.invoke(main, ["serve", "--config", str(cfg_path)])
    assert res_serve.exit_code == 0
    assert served_cfg["port"] == 9888

    # 3) service 서브커맨드 일괄 검증
    svc_events: list[str] = []

    class FakeServiceManager(ServiceManager):
        def install(self, cfg: AppConfig) -> Path | None:
            svc_events.append(f"install:{cfg.server.port}")
            return tmp_path / "dummy.plist"

        def uninstall(self) -> None:
            svc_events.append("uninstall")

        def start(self) -> None:
            svc_events.append("start")

        def stop(self) -> None:
            svc_events.append("stop")

        def restart(self) -> None:
            svc_events.append("restart")

        def status(self) -> ServiceStatus:
            return ServiceStatus(installed=True, running=True, detail="PID 777", pid=777)

    monkeypatch.setattr(
        "atlassian_local_mcp.cli.get_service_manager",
        lambda: FakeServiceManager(),
    )
    for sub in ("install", "start", "restart", "status", "stop", "uninstall"):
        res_sub = runner.invoke(main, ["service", sub])
        assert res_sub.exit_code == 0, res_sub.output
    assert svc_events == ["install:9888", "start", "restart", "stop", "uninstall"]

    # 4) logs
    res_no_log = runner.invoke(main, ["logs"])
    assert res_no_log.exit_code == 0
    assert "아직 생성되지 않았습니다" in res_no_log.output

    log_path.write_text("line1\nline2\nline3\n", encoding="utf-8")
    res_logs = runner.invoke(main, ["logs", "-n", "2"])
    assert res_logs.exit_code == 0
    assert res_logs.output == "line2\nline3\n"

    # 5) doctor (ok -> exit 0, fail 포함 -> exit 1)
    monkeypatch.setattr(
        "atlassian_local_mcp.cli.run_doctor",
        lambda: [CheckResult(name="설정 파일", status="ok", message="정상")],
    )
    res_doc_ok = runner.invoke(main, ["doctor"])
    assert res_doc_ok.exit_code == 0
    assert "[OK]" in res_doc_ok.output

    monkeypatch.setattr(
        "atlassian_local_mcp.cli.run_doctor",
        lambda: [CheckResult(name="MCP 헬스체크", status="fail", message="응답 없음", hint="시작")],
    )
    res_doc_fail = runner.invoke(main, ["doctor"])
    assert res_doc_fail.exit_code == 1
    assert "[FAIL]" in res_doc_fail.output
