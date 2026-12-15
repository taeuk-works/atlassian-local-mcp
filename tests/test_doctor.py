"""doctor 모듈 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Self
from urllib.error import URLError

import pytest

from atlassian_local_mcp.config import (
    AppConfig,
    AtlassianConfig,
    OAuthConfig,
    ServerConfig,
    save_config,
)
from atlassian_local_mcp.doctor import (
    CheckResult,
    check_mcp_health,
    check_oauth_token,
    parse_mcp_initialize_response,
    run_doctor,
)
from atlassian_local_mcp.runner import MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE
from atlassian_local_mcp.service import ServiceManager, ServiceStatus


def test_check_oauth_token_valid_expiring_expired_and_keyring(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """토큰 유효·만료 임박·만료(refresh_token 유/무) 및 keyring 폴백 판정을 검증한다."""
    now = 1_700_000_000.0
    token_path = tmp_path / "oauth-demo.json"

    # 1) 1시간 남음 -> ok
    token_path.write_text(
        json.dumps({"access_token": "tok", "refresh_token": "ref", "expires_at": now + 3600}),
        encoding="utf-8",
    )
    res_ok = check_oauth_token("demo", token_path=token_path, now=now)
    assert res_ok.status == "ok"
    assert "1시간" in res_ok.message

    # 2) 5분 남음 -> warn
    token_path.write_text(
        json.dumps({"access_token": "tok", "refresh_token": "ref", "expires_at": now + 300}),
        encoding="utf-8",
    )
    res_soon = check_oauth_token("demo", token_path=token_path, now=now)
    assert res_soon.status == "warn"
    assert "임박" in res_soon.message

    # 3) 만료되었으나 refresh_token 존재 -> warn
    token_path.write_text(
        json.dumps({"access_token": "tok", "refresh_token": "ref", "expires_at": now - 120}),
        encoding="utf-8",
    )
    res_expired_ref = check_oauth_token("demo", token_path=token_path, now=now)
    assert res_expired_ref.status == "warn"
    assert "refresh_token" in res_expired_ref.message

    # 4) 만료되었고 refresh_token 없음 -> fail
    token_path.write_text(
        json.dumps({"access_token": "tok", "expires_at": now - 120}),
        encoding="utf-8",
    )
    res_expired_no_ref = check_oauth_token("demo", token_path=token_path, now=now)
    assert res_expired_no_ref.status == "fail"

    # 5) 파일 없음(keyring 미허용) -> fail
    res_missing = check_oauth_token(
        "demo", token_path=tmp_path / "none.json", now=now, allow_keyring=False
    )
    assert res_missing.status == "fail"

    # 6) 파일 없지만 keyring에 유효 토큰 존재 -> ok
    def fake_get_password(service: str, username: str) -> str | None:
        if service == MCP_ATLASSIAN_OAUTH_KEYRING_SERVICE and username == "oauth-demo":
            return json.dumps({"access_token": "tok", "expires_at": now + 3600})
        return None

    monkeypatch.setattr("atlassian_local_mcp.runner.keyring.get_password", fake_get_password)
    res_keyring = check_oauth_token(
        "demo", token_path=tmp_path / "none.json", now=now, allow_keyring=True
    )
    assert res_keyring.status == "ok"
    assert "keyring" in res_keyring.message


def test_parse_mcp_initialize_response_json_and_sse() -> None:
    """MCP initialize의 JSON 응답과 SSE 응답을 모두 정상 파싱하는지 검증한다."""
    json_body = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "mcp-atlassian", "version": "0.24.10"},
            },
        }
    )
    parsed_json = parse_mcp_initialize_response(json_body, content_type="application/json")
    assert parsed_json["serverInfo"]["name"] == "mcp-atlassian"

    sse_body = f"event: message\ndata: {json_body}\n\n"
    parsed_sse = parse_mcp_initialize_response(sse_body, content_type="text/event-stream")
    assert parsed_sse["serverInfo"]["version"] == "0.24.10"


def test_parse_mcp_initialize_response_errors() -> None:
    """오류 응답이나 빈 본문에서 ValueError가 발생하는지 검증한다."""
    err_body = json.dumps(
        {"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "Invalid Request"}}
    )
    with pytest.raises(ValueError, match="오류 응답"):
        parse_mcp_initialize_response(err_body, content_type="application/json")

    with pytest.raises(ValueError, match="비어 있습니다"):
        parse_mcp_initialize_response("", content_type="application/json")


def test_check_mcp_health_bypasses_proxy_and_supports_ipv6_sse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """check_mcp_health가 ProxyHandler({})로 프록시를 우회하고 IPv6/SSE 응답을 처리하는지 검증한다."""
    captured: dict[str, Any] = {}
    sse_payload = (
        b"event: message\n"
        b'data: {"jsonrpc":"2.0","id":1,"result":{"serverInfo":{"name":"mcp-atlassian","version":"0.24.10"}}}\n\n'
    )

    class DummyResp:
        def __init__(self) -> None:
            self.headers = {"Content-Type": "text/event-stream"}

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def read(self) -> bytes:
            return sse_payload

    class DummyOpener:
        def open(self, req: Any, timeout: float = 5.0) -> DummyResp:
            captured["url"] = req.full_url
            captured["content_type"] = req.get_header("Content-type")
            captured["accept"] = req.get_header("Accept")
            captured["timeout"] = timeout
            return DummyResp()

    def fake_build_opener(*handlers: Any) -> DummyOpener:
        captured["handlers"] = handlers
        return DummyOpener()

    monkeypatch.setattr("atlassian_local_mcp.doctor.build_opener", fake_build_opener)

    res = check_mcp_health("::1", 47871)
    assert res.status == "ok"
    assert captured["url"] == "http://[::1]:47871/mcp"
    assert captured["content_type"] == "application/json"
    assert "text/event-stream" in captured["accept"]
    assert captured["handlers"][0].proxies == {}

    # 연결 실패 시 fail 반환
    class FailingOpener:
        def open(self, _req: Any, timeout: float = 5.0) -> Any:
            raise URLError("connection refused")

    monkeypatch.setattr("atlassian_local_mcp.doctor.build_opener", lambda *_h: FailingOpener())
    res_fail = check_mcp_health("127.0.0.1", 47871)
    assert res_fail.status == "fail"
    assert "연결 실패" in res_fail.message


def test_run_doctor_full_flow(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """run_doctor가 전체 진단 항목 6개를 순차 수행하는지 검증한다."""
    cfg_path = tmp_path / "config.toml"
    token_path = tmp_path / "oauth-demo.json"
    attach_dir = tmp_path / "files"
    attach_dir.mkdir()

    cfg = AppConfig(
        atlassian=AtlassianConfig(site_url="https://example.atlassian.net"),
        oauth=OAuthConfig(client_id="demo", cloud_id="cloud-1"),
        server=ServerConfig(port=47871),
    )
    save_config(cfg, cfg_path)
    token_path.write_text(
        json.dumps({"access_token": "tok", "expires_at": 4_102_444_800.0}),
        encoding="utf-8",
    )

    class DummyServiceManager(ServiceManager):
        def install(self, cfg: AppConfig) -> Path | None:
            return None

        def uninstall(self) -> None:
            pass

        def start(self) -> None:
            pass

        def stop(self) -> None:
            pass

        def restart(self) -> None:
            pass

        def status(self) -> ServiceStatus:
            return ServiceStatus(installed=True, running=True, detail="실행 중", pid=100)

    monkeypatch.setattr("atlassian_local_mcp.doctor.get_client_secret", lambda _c: "secret")
    monkeypatch.setattr(
        "atlassian_local_mcp.doctor.check_mcp_health",
        lambda host, port: CheckResult(name="MCP 헬스체크", status="ok", message="OK"),
    )

    results = run_doctor(
        config_path=cfg_path,
        token_path=token_path,
        attachments_dir=attach_dir,
        service_manager=DummyServiceManager(),
    )
    assert len(results) == 6
    assert all(r.status == "ok" for r in results)
