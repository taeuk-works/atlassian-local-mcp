"""cli 모듈 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from atlassian_local_mcp.cli import main
from atlassian_local_mcp.config import CONFIG_ENV_VAR, load_config
from atlassian_local_mcp.presets import get_scopes_for_profile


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


def test_client_config_command_all_clients() -> None:
    """client-config 커맨드가 4개 클라이언트 형식을 정상 출력하는지 검증한다."""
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


def test_init_non_interactive_with_mocked_keyring(
    monkeypatch,
    tmp_path: Path,
) -> None:
    """init --non-interactive가 config.toml 저장 및 mocked keyring 저장을 수행하는지 검증한다."""
    cfg_path = tmp_path / "config.toml"
    attachments_dir = tmp_path / "files"
    monkeypatch.setenv(CONFIG_ENV_VAR, str(cfg_path))
    monkeypatch.setattr("atlassian_local_mcp.cli.get_attachments_dir", lambda: attachments_dir)

    stored_secrets: dict[str, str] = {}

    def fake_set_secret(client_id: str, secret: str) -> None:
        stored_secrets[client_id] = secret

    monkeypatch.setattr("atlassian_local_mcp.cli.set_client_secret", fake_set_secret)

    runner = CliRunner()
    result = runner.invoke(
        main,
        [
            "init",
            "--non-interactive",
            "--site-url",
            "https://example.atlassian.net/",
            "--client-id",
            "demo-client-id",
            "--client-secret",
            "demo-super-secret",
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
    assert stored_secrets == {"demo-client-id": "demo-super-secret"}

    cfg = load_config(cfg_path)
    assert cfg.atlassian.site_url == "https://example.atlassian.net"
    assert cfg.atlassian.confluence_url == "https://example.atlassian.net/wiki"
    assert cfg.atlassian.jira_projects == ["PROJ1", "PROJ2"]
    assert cfg.atlassian.confluence_spaces == ["DOCS"]
    assert cfg.oauth.client_id == "demo-client-id"
    assert cfg.server.port == 9879
    assert cfg.server.profile == "readonly"


def test_init_non_interactive_missing_required_fails(monkeypatch, tmp_path: Path) -> None:
    """--non-interactive 모드에서 필수 인자가 빠지면 오류로 종료하는지 검증한다."""
    monkeypatch.setenv(CONFIG_ENV_VAR, str(tmp_path / "config.toml"))
    runner = CliRunner()
    result = runner.invoke(main, ["init", "--non-interactive", "--site-url", "https://example.atlassian.net"])
    assert result.exit_code != 0
    assert "--client-id" in result.output
    assert "--client-secret" in result.output
