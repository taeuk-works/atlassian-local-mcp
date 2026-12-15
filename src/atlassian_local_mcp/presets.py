"""프로파일별 MCP 도구 허용 목록과 OAuth 스코프 프리셋 정의."""

from __future__ import annotations

# Confluence 읽기 도구 (20개)
CONFLUENCE_READ_TOOLS: tuple[str, ...] = (
    "confluence_search",
    "confluence_get_page",
    "confluence_get_page_children",
    "confluence_get_space_page_tree",
    "confluence_get_comments",
    "confluence_get_labels",
    "confluence_get_inline_comments",
    "confluence_search_user",
    "confluence_get_page_history",
    "confluence_get_page_diff",
    "confluence_get_page_views",
    "confluence_get_attachments",
    "confluence_download_attachment",
    "confluence_download_content_attachments",
    "confluence_get_page_images",
    "confluence_list_page_templates",
    "confluence_get_page_template",
    "confluence_get_page_restrictions",
    "confluence_check_content_permissions",
    "confluence_get_space_permissions",
)

# Confluence 쓰기 도구 (13개)
CONFLUENCE_WRITE_TOOLS: tuple[str, ...] = (
    "confluence_add_label",
    "confluence_create_page",
    "confluence_update_page",
    "confluence_update_page_section",
    "confluence_move_page",
    "confluence_add_comment",
    "confluence_reply_to_comment",
    "confluence_add_inline_comment",
    "confluence_upload_attachment",
    "confluence_upload_attachments",
    "confluence_create_page_from_template",
    "confluence_copy_page",
    "confluence_delete_page",
)

# Jira 읽기 도구 (17개)
JIRA_READ_TOOLS: tuple[str, ...] = (
    "jira_search",
    "jira_get_issue",
    "jira_get_project_issues",
    "jira_get_all_projects",
    "jira_get_project_issue_types",
    "jira_get_create_fields",
    "jira_get_project_components",
    "jira_get_project_versions",
    "jira_get_transitions",
    "jira_get_worklog",
    "jira_get_agile_boards",
    "jira_get_board_issues",
    "jira_get_sprints_from_board",
    "jira_get_sprint_issues",
    "jira_search_assignable_users",
    "jira_get_user_profile",
    "jira_get_link_types",
)

# Jira 쓰기 도구 (10개)
JIRA_WRITE_TOOLS: tuple[str, ...] = (
    "jira_create_issue",
    "jira_update_issue",
    "jira_add_comment",
    "jira_edit_comment",
    "jira_transition_issue",
    "jira_assign_issue",
    "jira_add_worklog",
    "jira_link_to_epic",
    "jira_create_issue_link",
    "jira_add_issues_to_sprint",
)

# 기본 프로파일에서 의도적으로 제외하는 고위험 파괴적 도구 목록 (6개)
EXCLUDED_DESTRUCTIVE_TOOLS: tuple[str, ...] = (
    "jira_delete_issue",
    "jira_batch_create_issues",
    "jira_remove_issue_link",
    "confluence_delete_attachment",
    "confluence_delete_comment",
    "confluence_update_page_restrictions",
)

# 프로파일별 허용 도구 목록
# - standard: 읽기+쓰기 60개 (파괴적 6개 제외)
# - readonly: 읽기 전용 37개
PROFILES: dict[str, tuple[str, ...]] = {
    "standard": (
        CONFLUENCE_READ_TOOLS
        + CONFLUENCE_WRITE_TOOLS
        + JIRA_READ_TOOLS
        + JIRA_WRITE_TOOLS
    ),
    "readonly": CONFLUENCE_READ_TOOLS + JIRA_READ_TOOLS,
}

# 카테고리별 OAuth 스코프 (standard 기준 25개)
OAUTH_SCOPES_BY_CATEGORY: dict[str, tuple[str, ...]] = {
    "Confluence v1 (classic)": (
        "read:confluence-space.summary",
        "read:confluence-content.all",
        "read:confluence-content.summary",
        "search:confluence",
        "write:confluence-content",
        "write:confluence-file",
        "read:confluence-user",
        "read:confluence-props",
        "write:confluence-props",
    ),
    "Confluence v2 (granular)": (
        "read:page:confluence",
        "read:space:confluence",
        "read:hierarchical-content:confluence",
        "read:comment:confluence",
        "read:attachment:confluence",
        "read:space.permission:confluence",
        "write:page:confluence",
        "write:comment:confluence",
        "delete:page:confluence",
    ),
    "Jira (classic)": (
        "read:jira-work",
        "write:jira-work",
        "read:jira-user",
    ),
    "Jira Software (granular)": (
        "read:board-scope:jira-software",
        "read:sprint:jira-software",
        "write:sprint:jira-software",
    ),
    "공통": ("offline_access",),
}


def _is_readonly_scope(scope: str) -> bool:
    """쓰기·삭제 권한이 없는 읽기 전용(또는 공통) 스코프인지 판별한다."""
    return not scope.startswith(("write:", "delete:"))


def validate_profile(profile: str) -> str:
    """프로파일 이름 유효성을 검증하고 정규화된 이름을 반환한다."""
    normalized = profile.strip().lower()
    if normalized not in PROFILES:
        valid = ", ".join(PROFILES.keys())
        raise ValueError(
            f"지원하지 않는 프로파일입니다: '{profile}'. 사용 가능한 값: {valid}"
        )
    return normalized


def get_tools_for_profile(profile: str = "standard") -> tuple[str, ...]:
    """지정한 프로파일의 허용 도구 튜플을 반환한다."""
    return PROFILES[validate_profile(profile)]


def get_tools_csv(
    profile: str = "standard",
    *,
    extra_tools: list[str] | tuple[str, ...] = (),
    disabled_tools: list[str] | tuple[str, ...] = (),
) -> str:
    """프로파일과 추가/제외 도구 목록을 반영한 쉼표 구분 문자열을 반환한다."""
    disabled_set = {t.strip() for t in disabled_tools if t.strip()}
    result: list[str] = []
    seen: set[str] = set()

    for tool in (*get_tools_for_profile(profile), *(t.strip() for t in extra_tools if t.strip())):
        if tool in disabled_set or tool in seen:
            continue
        seen.add(tool)
        result.append(tool)

    return ",".join(result)


def get_scopes_by_category(profile: str = "standard") -> dict[str, tuple[str, ...]]:
    """프로파일에 맞는 카테고리별 OAuth 스코프 딕셔너리를 반환한다."""
    validated = validate_profile(profile)
    if validated == "standard":
        return dict(OAUTH_SCOPES_BY_CATEGORY)

    filtered: dict[str, tuple[str, ...]] = {}
    for category, scopes in OAUTH_SCOPES_BY_CATEGORY.items():
        readonly_scopes = tuple(s for s in scopes if _is_readonly_scope(s))
        if readonly_scopes:
            filtered[category] = readonly_scopes
    return filtered


def get_scopes_for_profile(profile: str = "standard") -> tuple[str, ...]:
    """프로파일에 맞는 전체 OAuth 스코프 튜플을 반환한다."""
    scopes: list[str] = []
    for category_scopes in get_scopes_by_category(profile).values():
        scopes.extend(category_scopes)
    return tuple(scopes)


def get_scopes_string(profile: str = "standard") -> str:
    """프로파일에 맞는 OAuth 스코프를 공백 구분 문자열로 반환한다."""
    return " ".join(get_scopes_for_profile(profile))
