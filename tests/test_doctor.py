"""doctor 모듈 단위 테스트."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from atlassian_local_mcp.doctor import (
    check_oauth_token,
    parse_mcp_initialize_response,
)


def test_check_oauth_token_valid_expiring_and_expired(tmp_path: Path) -> None:
    """토큰 유효·만료 임박·만료(refresh_token 유/무) 판정을 검증한다."""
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

    # 5) 파일 없음 -> fail
    res_missing = check_oauth_token("demo", token_path=tmp_path / "none.json", now=now)
    assert res_missing.status == "fail"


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

    sse_body = (
        "event: message\n"
        f"data: {json_body}\n\n"
    )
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
