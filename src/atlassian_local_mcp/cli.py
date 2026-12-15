"""atlassian-local-mcp 명령줄 인터페이스(Click)."""

from __future__ import annotations

import json
import sys
import time
from collections import deque
from pathlib import Path

import click

from atlassian_local_mcp import __version__
from atlassian_local_mcp.config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    DEFAULT_PROFILE,
    DEFAULT_REDIRECT_URI,
    AppConfig,
    AtlassianConfig,
    ConfigError,
    OAuthConfig,
    ServerConfig,
    get_attachments_dir,
    get_log_file_path,
    load_config,
    parse_csv_items,
    save_config,
)
from atlassian_local_mcp.doctor import run_doctor
from atlassian_local_mcp.presets import (
    PROFILES,
    get_scopes_by_category,
    get_scopes_for_profile,
    get_scopes_string,
)
from atlassian_local_mcp.runner import (
    resolve_and_save_cloud_id,
    run_oauth_setup,
    run_server,
)
from atlassian_local_mcp.secrets import SecretStorageError, set_client_secret
from atlassian_local_mcp.service import (
    ServiceError,
    get_service_manager,
    is_port_in_use,
)


def _fail(message: str, *, code: int = 1) -> None:
    """오류 메시지를 stderr로 출력하고 프로세스를 종료한다."""
    click.echo(f"오류: {message}", err=True)
    raise SystemExit(code)


@click.group(help="로컬 공유 Atlassian MCP 서버 설정·인증·서비스 관리 CLI")
@click.version_option(version=__version__, prog_name="atlassian-local-mcp")
def main() -> None:
    """최상위 CLI 그룹."""


@main.command("init", help="Atlassian 사이트 및 OAuth 앱 초기 설정을 생성한다.")
@click.option("--site-url", type=str, default=None, help="Atlassian 사이트 URL (예: https://your-site.atlassian.net)")
@click.option("--confluence-url", type=str, default=None, help="Confluence URL (미지정 시 <site-url>/wiki)")
@click.option("--jira-url", type=str, default=None, help="Jira URL (미지정 시 <site-url>)")
@click.option("--client-id", type=str, default=None, help="Atlassian OAuth 3LO 앱 Client ID")
@click.option("--client-secret", type=str, default=None, help="Atlassian OAuth 3LO 앱 Client Secret")
@click.option("--cloud-id", type=str, default="", help="Atlassian Cloud ID (선택, auth 시 자동 탐지)")
@click.option("--jira-projects", type=str, default=None, help="허용 Jira 프로젝트 키 목록 (쉼표 구분, 선택)")
@click.option("--confluence-spaces", type=str, default=None, help="허용 Confluence 스페이스 키 목록 (쉼표 구분, 선택)")
@click.option("--port", type=int, default=None, help=f"로컬 HTTP 포트 (기본: {DEFAULT_PORT})")
@click.option(
    "--profile",
    type=click.Choice(list(PROFILES.keys()), case_sensitive=False),
    default=None,
    help=f"도구/스코프 프로파일 (기본: {DEFAULT_PROFILE})",
)
@click.option(
    "--redirect-uri",
    type=str,
    default=DEFAULT_REDIRECT_URI,
    show_default=True,
    help="OAuth Redirect URI",
)
@click.option(
    "--non-interactive",
    is_flag=True,
    default=False,
    help="대화형 프롬프트 없이 전달된 옵션만으로 설정을 저장한다.",
)
def init_cmd(
    site_url: str | None,
    confluence_url: str | None,
    jira_url: str | None,
    client_id: str | None,
    client_secret: str | None,
    cloud_id: str,
    jira_projects: str | None,
    confluence_spaces: str | None,
    port: int | None,
    profile: str | None,
    redirect_uri: str,
    non_interactive: bool,
) -> None:
    """초기 설정 파일(config.toml)과 keyring 시크릿을 저장한다."""
    if non_interactive:
        missing = [
            flag
            for flag, value in (
                ("--site-url", site_url),
                ("--client-id", client_id),
                ("--client-secret", client_secret),
            )
            if not value or not value.strip()
        ]
        if missing:
            _fail(
                f"--non-interactive 모드에서는 필수 옵션을 모두 지정해야 합니다: {', '.join(missing)}"
            )
        final_site_url = site_url or ""
        final_client_id = client_id or ""
        final_client_secret = client_secret or ""
        final_jira_projects = parse_csv_items(jira_projects)
        final_confluence_spaces = parse_csv_items(confluence_spaces)
        final_port = port if port is not None else DEFAULT_PORT
        final_profile = (profile or DEFAULT_PROFILE).lower()
    else:
        click.echo("Atlassian 로컬 MCP 서버 초기 설정을 시작합니다.\n")
        final_site_url = site_url or click.prompt(
            "Atlassian 사이트 URL (예: https://your-site.atlassian.net)"
        )
        final_client_id = client_id or click.prompt("OAuth Client ID")
        final_client_secret = client_secret or click.prompt(
            "OAuth Client Secret", hide_input=True
        )
        jira_raw = (
            jira_projects
            if jira_projects is not None
            else click.prompt(
                "허용할 Jira 프로젝트 키 (쉼표 구분, 전체 허용은 빈칸)",
                default="",
                show_default=False,
            )
        )
        spaces_raw = (
            confluence_spaces
            if confluence_spaces is not None
            else click.prompt(
                "허용할 Confluence 스페이스 키 (쉼표 구분, 전체 허용은 빈칸)",
                default="",
                show_default=False,
            )
        )
        final_jira_projects = parse_csv_items(jira_raw)
        final_confluence_spaces = parse_csv_items(spaces_raw)
        final_port = (
            port
            if port is not None
            else click.prompt("로컬 MCP 서버 포트", type=int, default=DEFAULT_PORT)
        )
        final_profile = (
            profile
            if profile is not None
            else click.prompt(
                "도구 프로파일",
                type=click.Choice(list(PROFILES.keys()), case_sensitive=False),
                default=DEFAULT_PROFILE,
            )
        ).lower()

    try:
        cfg = AppConfig(
            atlassian=AtlassianConfig(
                site_url=final_site_url,
                confluence_url=confluence_url or "",
                jira_url=jira_url or "",
                jira_projects=final_jira_projects,
                confluence_spaces=final_confluence_spaces,
            ),
            oauth=OAuthConfig(
                client_id=final_client_id,
                cloud_id=cloud_id,
                redirect_uri=redirect_uri,
            ),
            server=ServerConfig(
                host=DEFAULT_HOST,
                port=final_port,
                profile=final_profile,
            ),
        )
        set_client_secret(cfg.oauth.client_id, final_client_secret)
        saved_path = save_config(cfg)
        attachments_dir = get_attachments_dir()
        attachments_dir.mkdir(parents=True, exist_ok=True)
    except (ConfigError, SecretStorageError, OSError) as exc:
        _fail(str(exc))
        return

    click.echo(f"설정을 저장했습니다: {saved_path}")
    click.echo(f"- Confluence URL: {cfg.atlassian.confluence_url}")
    click.echo(f"- Jira URL:       {cfg.atlassian.jira_url}")
    click.echo(f"- 프로파일:       {cfg.server.profile} (도구 {len(PROFILES[cfg.server.profile])}개)")
    click.echo(f"- 엔드포인트:     http://{cfg.server.host}:{cfg.server.port}/mcp")
    click.echo(f"- 첨부 디렉터리:  {attachments_dir}")
    click.echo("\n다음 단계: 'atlassian-local-mcp auth'를 실행해 OAuth 인증을 완료하세요.")


@main.command("auth", help="OAuth 3LO 인증을 진행하고 cloud_id를 설정에 자동 반영한다.")
def auth_cmd() -> None:
    """OAuth 3LO 인증 마법사를 실행하고 cloud_id를 자동 탐지한다."""
    try:
        cfg = load_config()
        exit_code = run_oauth_setup(cfg)
    except (ConfigError, SecretStorageError, FileNotFoundError) as exc:
        _fail(str(exc))
        return

    if exit_code != 0:
        _fail(f"OAuth 인증이 정상 완료되지 않았습니다 (exit={exit_code}).", code=exit_code)

    try:
        detected_cloud_id = resolve_and_save_cloud_id(cfg)
    except RuntimeError as exc:
        click.echo(f"경고: cloud_id 자동 탐지에 실패했습니다: {exc}", err=True)
        detected_cloud_id = None

    if detected_cloud_id:
        click.echo(f"OAuth 인증 완료! cloud_id를 설정에 반영했습니다: {detected_cloud_id}")
    else:
        click.echo(
            "OAuth 인증이 완료되었습니다. cloud_id를 자동으로 찾지 못했으므로 필요 시 config.toml에 직접 입력하세요."
        )


@main.command("serve", help="로컬 MCP 서버를 포그라운드로 실행한다.")
@click.option("--stdio", is_flag=True, default=False, help="HTTP 대신 stdio 트랜스포트로 실행")
@click.option(
    "--log-file",
    type=click.Path(path_type=Path),
    default=None,
    help="HTTP 모드 표준출력/에러를 기록할 로그 파일 경로",
)
def serve_cmd(stdio: bool, log_file: Path | None) -> None:
    """mcp-atlassian 서버를 실행한다."""
    try:
        cfg = load_config()
    except ConfigError as exc:
        _fail(str(exc))
        return

    if not stdio and is_port_in_use(cfg.server.host, cfg.server.port):
        _fail(
            f"포트 {cfg.server.host}:{cfg.server.port}이(가) 이미 사용 중입니다. "
            "기존 서비스 상태를 확인하세요 (atlassian-local-mcp service status)."
        )

    try:
        exit_code = run_server(cfg, stdio=stdio, log_file=log_file)
    except (SecretStorageError, FileNotFoundError) as exc:
        _fail(str(exc))
        return

    if exit_code != 0:
        raise SystemExit(exit_code)


@main.group("service", help="OS 백그라운드 서비스(macOS launchd / Windows 작업 스케줄러)를 관리한다.")
def service_group() -> None:
    """백그라운드 서비스 제어 서브그룹."""


@service_group.command("install", help="백그라운드 서비스를 등록하고 시작한다.")
def service_install_cmd() -> None:
    """백그라운드 서비스 등록."""
    try:
        cfg = load_config()
        manager = get_service_manager()
        artifact = manager.install(cfg)
    except (ConfigError, ServiceError) as exc:
        _fail(str(exc))
        return

    click.echo("백그라운드 서비스를 등록하고 시작했습니다.")
    if artifact is not None:
        click.echo(f"- 서비스 정의 파일: {artifact}")
    click.echo(f"- 로그 파일:       {get_log_file_path()}")
    click.echo(f"- 엔드포인트:      http://{cfg.server.host}:{cfg.server.port}/mcp")


@service_group.command("uninstall", help="백그라운드 서비스를 중지하고 등록 해제한다.")
def service_uninstall_cmd() -> None:
    """백그라운드 서비스 등록 해제."""
    try:
        get_service_manager().uninstall()
    except ServiceError as exc:
        _fail(str(exc))
        return
    click.echo("백그라운드 서비스를 제거했습니다.")


@service_group.command("start", help="등록된 백그라운드 서비스를 시작한다.")
def service_start_cmd() -> None:
    """백그라운드 서비스 시작."""
    try:
        get_service_manager().start()
    except ServiceError as exc:
        _fail(str(exc))
        return
    click.echo("백그라운드 서비스를 시작했습니다.")


@service_group.command("stop", help="실행 중인 백그라운드 서비스를 중지한다.")
def service_stop_cmd() -> None:
    """백그라운드 서비스 중지."""
    try:
        get_service_manager().stop()
    except ServiceError as exc:
        _fail(str(exc))
        return
    click.echo("백그라운드 서비스를 중지했습니다.")


@service_group.command("restart", help="백그라운드 서비스를 재시작한다.")
def service_restart_cmd() -> None:
    """백그라운드 서비스 재시작."""
    try:
        get_service_manager().restart()
    except ServiceError as exc:
        _fail(str(exc))
        return
    click.echo("백그라운드 서비스를 재시작했습니다.")


@service_group.command("status", help="백그라운드 서비스 등록 및 실행 상태를 확인한다.")
def service_status_cmd() -> None:
    """백그라운드 서비스 상태 출력."""
    try:
        st = get_service_manager().status()
    except ServiceError as exc:
        _fail(str(exc))
        return

    state_label = "실행 중" if st.running else ("등록됨(중지)" if st.installed else "미등록")
    click.echo(f"상태: {state_label}")
    click.echo(f"상세: {st.detail}")


@main.command("logs", help="백그라운드 서버 로그를 조회한다.")
@click.option("-n", "--lines", type=int, default=100, show_default=True, help="출력할 마지막 줄 수")
@click.option("-f", "--follow", is_flag=True, default=False, help="새 로그를 실시간으로 계속 출력")
def logs_cmd(lines: int, follow: bool) -> None:
    """서버 로그 파일 마지막 N줄을 출력한다."""
    if lines < 1:
        _fail("--lines 값은 1 이상이어야 합니다.")

    log_path = get_log_file_path()
    if not log_path.is_file():
        click.echo(f"로그 파일이 아직 생성되지 않았습니다: {log_path}")
        return

    with log_path.open("r", encoding="utf-8", errors="replace") as fp:
        tail = deque(fp, maxlen=lines)
        for line in tail:
            click.echo(line, nl=False)

        if not follow:
            return

        try:
            while True:
                line = fp.readline()
                if line:
                    click.echo(line, nl=False)
                else:
                    time.sleep(0.3)
        except KeyboardInterrupt:
            return


@main.command("doctor", help="설정·시크릿·토큰·서비스·MCP 엔드포인트를 종합 점검한다.")
def doctor_cmd() -> None:
    """종합 진단 결과를 출력하고 실패 항목이 있으면 exit code 1로 종료한다."""
    results = run_doctor()
    has_failure = False

    tag_map = {"ok": "[OK]  ", "warn": "[WARN]", "fail": "[FAIL]"}
    for item in results:
        tag = tag_map[item.status]
        click.echo(f"{tag} {item.name}: {item.message}")
        if item.hint:
            click.echo(f"       -> {item.hint}")
        if item.status == "fail":
            has_failure = True

    if has_failure:
        raise SystemExit(1)


@main.command("client-config", help="AI 클라이언트별 MCP 연결 설정 스니펫을 출력한다.")
@click.option(
    "--client",
    type=click.Choice(["generic", "claude", "antigravity", "codex"], case_sensitive=False),
    default="generic",
    show_default=True,
    help="설정 형식을 출력할 대상 클라이언트",
)
@click.option("--name", type=str, default="atlassian", show_default=True, help="클라이언트에 등록할 MCP 서버 이름")
@click.option("--port", type=int, default=None, help="포트 오버라이드 (미지정 시 설정 파일 또는 기본 포트)")
def client_config_cmd(client: str, name: str, port: int | None) -> None:
    """클라이언트별 MCP 연결 스니펫을 생성한다."""
    host = DEFAULT_HOST
    resolved_port = port

    if resolved_port is None:
        try:
            cfg = load_config()
            host = cfg.server.host
            resolved_port = cfg.server.port
        except ConfigError:
            resolved_port = DEFAULT_PORT

    connect_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
    url = f"http://{connect_host}:{resolved_port}/mcp"
    target = client.lower()

    if target == "generic":
        snippet = {"mcpServers": {name: {"url": url}}}
        click.echo(json.dumps(snippet, indent=2, ensure_ascii=False))
    elif target == "claude":
        click.echo("# Claude Code CLI 등록 명령:")
        click.echo(f"claude mcp add --transport http {name} {url}\n")
        click.echo("# 또는 ~/.claude.json 의 mcpServers 항목:")
        snippet = {"mcpServers": {name: {"type": "http", "url": url}}}
        click.echo(json.dumps(snippet, indent=2, ensure_ascii=False))
    elif target == "antigravity":
        click.echo("# Antigravity mcp_config.json:")
        snippet = {"mcpServers": {name: {"serverUrl": url}}}
        click.echo(json.dumps(snippet, indent=2, ensure_ascii=False))
    elif target == "codex":
        click.echo("# ~/.codex/config.toml:")
        click.echo(f"[mcp_servers.{name}]")
        click.echo(f'url = "{url}"')


@main.command("scopes", help="Atlassian Developer Console에 등록할 OAuth 스코프 목록을 출력한다.")
@click.option(
    "--profile",
    type=click.Choice(list(PROFILES.keys()), case_sensitive=False),
    default=DEFAULT_PROFILE,
    show_default=True,
    help="출력할 스코프 프로파일",
)
@click.option("--raw", is_flag=True, default=False, help="공백 구분 한 줄 문자열만 출력")
def scopes_cmd(profile: str, raw: bool) -> None:
    """프로파일별 OAuth 스코프 목록을 출력한다."""
    normalized = profile.lower()
    if raw:
        click.echo(get_scopes_string(normalized))
        return

    total = len(get_scopes_for_profile(normalized))
    click.echo(f"프로파일 '{normalized}' OAuth 스코프 (총 {total}개):\n")
    for category, scopes in get_scopes_by_category(normalized).items():
        click.echo(f"[{category}] ({len(scopes)}개)")
        for scope in scopes:
            click.echo(f"  - {scope}")
        click.echo()

    click.echo("공백 구분 문자열 (ATLASSIAN_OAUTH_SCOPE):")
    click.echo(get_scopes_string(normalized))


if __name__ == "__main__":
    sys.exit(main())
