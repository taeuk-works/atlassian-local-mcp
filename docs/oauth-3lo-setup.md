# OAuth 2.0 (3LO) 앱 설정 가이드

Atlassian Developer Console에서 개인 OAuth 2.0 (3LO) 앱을 생성하고 프로파일별 스코프를 구성하는 절차입니다.

## 프로파일 비교

| 프로파일 | 허용 도구 수 | 필요 스코프 수 | 특징 |
| --- | --- | --- | --- |
| `standard` | **60개** (Confluence 읽기 20 + 쓰기 13, Jira 읽기 17 + 쓰기 10) | **25개** | 일반 업무용. 파괴적 도구 6개는 기본 제외 |
| `readonly` | **37개** (Confluence 읽기 20, Jira 읽기 17) | **17개** | 조회·검색 전용 (`write:*`, `delete:*` 스코프 제외 + `offline_access` 포함) |

> 터미널에서 현재 프로파일에 필요한 스코프 목록을 바로 확인하려면 다음 명령을 실행하세요.
> ```bash
> atlassian-local-mcp scopes --profile standard
> atlassian-local-mcp scopes --profile readonly
> ```

---

## 1단계: Atlassian Developer Console 앱 생성

1. [Atlassian Developer Console](https://developer.atlassian.com/console/myapps/)에 대상 Atlassian 계정(`https://your-org.atlassian.net` 접근 계정)으로 로그인합니다.
2. **Create** → **OAuth 2.0 integration**을 선택하고 앱 이름(예: `atlassian-local-mcp-personal`)을 입력해 생성합니다.

## 2단계: Callback URL 등록

1. 좌측 메뉴 **Authorization** → **OAuth 2.0 (3LO)** 옆 **Configure**를 클릭합니다.
2. **Callback URL**에 아래 주소를 정확히 입력하고 **Save changes**를 누릅니다.
   - `http://localhost:8080/callback`
   - 포트(`8080`)나 경로(`/callback`)가 다르면 `atlassian-local-mcp auth` 단계에서 콜백 수신이 실패합니다.

## 3단계: API 권한(스코프) 추가

좌측 메뉴 **Permissions**에서 아래 API를 각각 **Add** → **Configure**한 뒤, 사용할 프로파일(`standard` 또는 `readonly`)에 맞게 스코프를 선택합니다.

- **Confluence API** (Classic scopes 및 Granular scopes 탭 모두 확인)
- **Jira API** (Classic scopes 및 Jira Software Granular scopes 확인)
- **User identity API** 등은 위 Confluence/Jira 권한 설정 흐름 및 `offline_access` 자동 부여 여부를 확인합니다.

---

## 스코프 체크리스트 (총 25개)

### 1) Confluence API — v1 Classic (9개)

| 체크 | 스코프 | 구분 | `standard` | `readonly` | 비고 |
| --- | --- | --- | --- | --- | --- |
| [ ] | `read:confluence-space.summary` | Classic | O | O | 스페이스 요약 조회 |
| [ ] | `read:confluence-content.all` | Classic | O | O | 콘텐츠 전체 조회 |
| [ ] | `read:confluence-content.summary` | Classic | O | O | 콘텐츠 요약 조회 |
| [ ] | `search:confluence` | Classic | O | O | CQL/키워드 검색 |
| [ ] | `read:confluence-user` | Classic | O | O | Confluence 사용자 조회 |
| [ ] | `read:confluence-props` | Classic | O | O | 콘텐츠 속성 조회 |
| [ ] | `write:confluence-content` | Classic | O | - | 콘텐츠 생성·수정 |
| [ ] | `write:confluence-file` | Classic | O | - | 첨부파일 업로드 |
| [ ] | `write:confluence-props` | Classic | O | - | 콘텐츠 속성 수정 |

### 2) Confluence API — v2 Granular (9개)

| 체크 | 스코프 | 구분 | `standard` | `readonly` | 비고 |
| --- | --- | --- | --- | --- | --- |
| [ ] | `read:page:confluence` | Granular | O | O | 페이지 조회 |
| [ ] | `read:space:confluence` | Granular | O | O | 스페이스 조회 |
| [ ] | `read:hierarchical-content:confluence` | Granular | O | O | 하위 페이지 트리 조회 |
| [ ] | `read:comment:confluence` | Granular | O | O | 댓글 조회 |
| [ ] | `read:attachment:confluence` | Granular | O | O | 첨부파일 메타/조회 |
| [ ] | `read:space.permission:confluence` | Granular | O | O | 스페이스 권한 조회 |
| [ ] | `write:page:confluence` | Granular | O | - | 페이지 생성·수정 |
| [ ] | `write:comment:confluence` | Granular | O | - | 댓글 작성·수정 |
| [ ] | `delete:page:confluence` | Granular | O | - | 페이지 삭제 스코프 (소프트 삭제 등 API 지원 범위) |

### 3) Jira API — Classic (3개)

| 체크 | 스코프 | 구분 | `standard` | `readonly` | 비고 |
| --- | --- | --- | --- | --- | --- |
| [ ] | `read:jira-work` | Classic | O | O | 이슈·프로젝트·검색 조회 |
| [ ] | `read:jira-user` | Classic | O | O | Jira 사용자 조회 |
| [ ] | `write:jira-work` | Classic | O | - | 이슈 생성·수정·전환·댓글 |

### 4) Jira API — Jira Software Granular (3개)

| 체크 | 스코프 | 구분 | `standard` | `readonly` | 비고 |
| --- | --- | --- | --- | --- | --- |
| [ ] | `read:board-scope:jira-software` | Granular | O | O | 애자일 보드 조회 |
| [ ] | `read:sprint:jira-software` | Granular | O | O | 스프린트 조회 |
| [ ] | `write:sprint:jira-software` | Granular | O | - | 스프린트 이슈 추가·갱신 |

### 5) 공통 오프라인 토큰 스코프 (1개)

| 체크 | 스코프 | 구분 | `standard` | `readonly` | 비고 |
| --- | --- | --- | --- | --- | --- |
| [ ] | `offline_access` | 공통 | O | O | Refresh Token 발급 필수 |

---

## 4단계: Client ID / Client Secret 확인 및 초기 인증

1. 좌측 메뉴 **Settings**에서 **Client ID**와 **Secret**을 복사합니다.
2. 아래 명령으로 설정 파일 생성 및 보안 저장소 등록을 진행합니다.
   ```bash
   atlassian-local-mcp init --profile standard --port 47871
   atlassian-local-mcp auth
   ```
3. 브라우저 동의 화면에서 대상 사이트(`https://your-org.atlassian.net`)를 선택하고 **Accept**를 클릭합니다. `auth` 명령이 `cloud_id`를 자동으로 탐지해 저장합니다.

---

## 권한(스코프) 변경 후 재승인 절차

Developer Console에서 스코프를 추가·제거하거나, 로컬 프로파일(`standard` ↔ `readonly`)을 변경한 경우 **기존 Refresh Token에는 새 스코프가 반영되지 않습니다.** 반드시 아래 순서로 재승인하세요.

- [ ] **1. Developer Console 스코프 저장 확인**: 위 체크리스트 기준으로 변경된 스코프가 저장되었는지 확인합니다.
- [ ] **2. 로컬 프로파일 갱신** (프로파일 전환 시):
  ```bash
  atlassian-local-mcp init --profile <standard|readonly>
  ```
- [ ] **3. OAuth 재동의 실행**:
  ```bash
  atlassian-local-mcp auth
  ```
  - 브라우저에서 변경된 권한 목록을 확인하고 다시 동의합니다.
- [ ] **4. 서비스 재시작 및 검증**:
  ```bash
  atlassian-local-mcp service restart
  atlassian-local-mcp doctor
  ```
