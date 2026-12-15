"""presets 모듈 단위 테스트."""

from __future__ import annotations

import pytest

from atlassian_local_mcp.presets import (
    CONFLUENCE_READ_TOOLS,
    CONFLUENCE_WRITE_TOOLS,
    EXCLUDED_DESTRUCTIVE_TOOLS,
    JIRA_READ_TOOLS,
    JIRA_WRITE_TOOLS,
    PROFILES,
    get_scopes_by_category,
    get_scopes_for_profile,
    get_scopes_string,
    get_tools_csv,
    get_tools_for_profile,
    validate_profile,
)


def test_tool_counts_per_category_and_profile() -> None:
    """카테고리별·프로파일별 도구 개수와 중복 없음을 검증한다."""
    assert len(CONFLUENCE_READ_TOOLS) == 20
    assert len(CONFLUENCE_WRITE_TOOLS) == 13
    assert len(JIRA_READ_TOOLS) == 17
    assert len(JIRA_WRITE_TOOLS) == 10

    standard_tools = get_tools_for_profile("standard")
    readonly_tools = get_tools_for_profile("readonly")

    assert len(standard_tools) == 60
    assert len(set(standard_tools)) == 60
    assert len(readonly_tools) == 37
    assert len(set(readonly_tools)) == 37
    assert set(readonly_tools).issubset(set(standard_tools))


def test_destructive_tools_excluded_from_all_profiles() -> None:
    """고위험 파괴적 도구가 기본 프로파일에 포함되지 않음을 검증한다."""
    assert len(EXCLUDED_DESTRUCTIVE_TOOLS) == 6
    for profile_name, tools in PROFILES.items():
        tool_set = set(tools)
        for destructive in EXCLUDED_DESTRUCTIVE_TOOLS:
            assert destructive not in tool_set, (
                f"{destructive}가 {profile_name} 프로파일에 포함되어 있습니다."
            )


def test_oauth_scope_counts_and_filtering() -> None:
    """standard(25개)와 readonly(17개) OAuth 스코프 구성을 검증한다."""
    standard_scopes = get_scopes_for_profile("standard")
    readonly_scopes = get_scopes_for_profile("readonly")

    assert len(standard_scopes) == 25
    assert len(set(standard_scopes)) == 25
    assert len(readonly_scopes) == 17
    assert len(set(readonly_scopes)) == 17

    assert "offline_access" in standard_scopes
    assert "offline_access" in readonly_scopes

    for scope in readonly_scopes:
        assert not scope.startswith("write:")
        assert not scope.startswith("delete:")

    categories = get_scopes_by_category("standard")
    assert len(categories["Confluence v1 (classic)"]) == 9
    assert len(categories["Confluence v2 (granular)"]) == 9
    assert len(categories["Jira (classic)"]) == 3
    assert len(categories["Jira Software (granular)"]) == 3
    assert len(categories["공통"]) == 1

    assert get_scopes_string("readonly") == " ".join(readonly_scopes)


def test_tools_csv_extra_and_disabled() -> None:
    """추가/제외 도구가 ENABLED_TOOLS 문자열에 정확히 반영되는지 검증한다."""
    csv_value = get_tools_csv(
        "readonly",
        extra_tools=["jira_create_issue", "jira_search"],
        disabled_tools=["confluence_get_page_views"],
    )
    tools = csv_value.split(",")
    assert "jira_create_issue" in tools
    assert "confluence_get_page_views" not in tools
    assert len(tools) == 37  # -1 +1 (중복 jira_search는 무시)


def test_invalid_profile_rejected() -> None:
    """알 수 없는 프로파일 이름을 거부하는지 검증한다."""
    with pytest.raises(ValueError, match="지원하지 않는 프로파일"):
        validate_profile("admin")
