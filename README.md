# atlassian-local-mcp

Atlassian Cloud(Confluence · Jira)용 개인 OAuth 2.0 (3LO) 기반 **단일 로컬 HTTP 공유 MCP(Model Context Protocol) 서버**입니다.

## 왜 단일 로컬 HTTP 공유 서버인가?

여러 AI 클라이언트 세션(예: 터미널 여러 개, IDE, 에이전트)이 `stdio` 모드로 MCP 서버를 각자 실행하면, 모든 프로세스가 동일한 OAuth 2.0 Refresh Token으로 동시에 토큰을 갱신하려 합니다. Atlassian Cloud는 **Refresh Token Rotation(일회용 회전)** 을 사용하므로, 한 세션이 갱신한 직후 다른 세션이 이전 토큰으로 갱신을 시도하면 토큰 전체가 즉시 무효화됩니다.

`atlassian-local-mcp`는 로컬 루프백(`http://127.0.0.1:47871/mcp`)에 **단일 백그라운드 데몬**으로 상주하여 토큰 갱신을 직렬화하고, 모든 AI 세션이 하나의 인증 상태를 안전하게 공유하도록 설계되었습니다.

```text
┌──────────────────┐
│ Claude Code      │──┐
├──────────────────┤  │   HTTP (Streamable MCP)    ┌───────────────────────────┐      OAuth 2.0 (3LO)      ┌─────────────────┐
│ Antigravity      │──┼───────────────────────────▶│ atlassian-local-mcp       │──────────────────────────▶│ Atlassian Cloud │
├──────────────────┤  │  http://127.0.0.1:47871/mcp│ (단일 로컬 데몬 / 락 직렬화)│◀──────────────────────────│ (Confluence/Jira│
│ Codex / 기타 MCP │──┘                            └─────────────┬─────────────┘  Refresh Token Rotation   └─────────────────┘
└──────────────────┘                                             │
                                                                 ▼
                               OS 보안 저장소(Client Secret·폴백) / 토큰 파일(~/.mcp-atlassian)
```

---

## 빠른 시작 (5단계)

1. **OAuth 2.0 (3LO) 앱 생성**
   - Atlassian Developer Console에서 개인 앱을 생성하고 Callback URL을 `http://localhost:8080/callback`으로 등록합니다.
   - 필요한 API 스코프를 부여합니다. 상세 절차는 [OAuth 2.0 (3LO) 앱 설정 가이드](docs/oauth-3lo-setup.md)를 참고하세요.

2. **패키지 설치 (macOS · Windows 공통)**
   - 사내 프록시·사설 CA 인증서 환경에서는 OS 인증서 저장소를 사용하는 `--native-tls` 옵션을 권장합니다.

   ```bash
   # uv 사용 시 (권장)
   uv tool install --native-tls git+https://github.com/taeuk-works/atlassian-local-mcp.git

   # pipx 사용 시
   pipx install git+https://github.com/taeuk-works/atlassian-local-mcp.git
   ```

3. **초기 설정 및 OAuth 인증**
   - `init`으로 프로파일·포트·Client ID를 설정하고 OS 보안 저장소에 Client Secret을 저장한 뒤, `auth`로 브라우저 동의 및 `cloud_id` 자동 탐지를 완료합니다.

   ```bash
   atlassian-local-mcp init --profile standard --port 47871
   atlassian-local-mcp auth
   ```

4. **백그라운드 서비스 등록**
   - macOS는 `launchd`, Windows는 작업 스케줄러(`AtlassianLocalMCP`)로 상시 실행 서비스를 등록·기동합니다.

   ```bash
   atlassian-local-mcp service install
   ```

5. **상태 점검 및 AI 클라이언트 연결**
   - `doctor`로 설정·시크릿·토큰·첨부 디렉터리·서비스·JSON-RPC `initialize` 6개 항목을 일괄 확인하고, `client-config` 출력값을 AI 클라이언트에 등록합니다.

   ```bash
   atlassian-local-mcp doctor
   atlassian-local-mcp client-config --client claude
   ```

---

## CLI 명령어 요약

| 명령어 | 설명 |
| --- | --- |
| `atlassian-local-mcp init [--profile standard\|readonly] [--port 47871] [--non-interactive]` | 설정 파일 생성 및 OS 보안 저장소에 Client Secret 저장 (`ATLASSIAN_OAUTH_CLIENT_SECRET` 환경변수 지원, 재실행 시 기존 `cloud_id` 보존) |
| `atlassian-local-mcp auth` | OAuth 2.0 3LO 브라우저 동의 진행 및 `cloud_id` 자동 탐지·저장 |
| `atlassian-local-mcp serve [--stdio] [--log-file <path>] [--config <path>]` | 포그라운드 실행 (디버깅용; 다중 세션 공유는 서비스 모드 권장) |
| `atlassian-local-mcp service <install\|uninstall\|start\|stop\|restart\|status>` | 백그라운드 서비스 등록·제거·제어·상태 조회 |
| `atlassian-local-mcp logs [-n 100] [-f\|--follow]` | 서비스 로그 출력 (줄 수 지정 및 실시간 추적) |
| `atlassian-local-mcp doctor` | 설정·시크릿·토큰·첨부 디렉터리·서비스·MCP `initialize` 6개 항목 일괄 점검 |
| `atlassian-local-mcp client-config [--client generic\|claude\|antigravity\|codex] [--name <이름>] [--port <포트>]` | AI 클라이언트별 HTTP MCP 연결 설정 스니펫 생성 |
| `atlassian-local-mcp scopes [--profile standard\|readonly] [--raw]` | 프로파일별 필요한 OAuth 스코프 목록 출력 (`--raw`는 공백 구분 원문 출력) |

---

## OS별 경로 및 서비스 사양

| 항목 | macOS | Windows |
| --- | --- | --- |
| **설정 파일 (`config.toml`)** | `~/Library/Application Support/atlassian-local-mcp/config.toml` | `%LOCALAPPDATA%\atlassian-local-mcp\config.toml` |
| **설정 경로 환경변수 오버라이드** | `ATLASSIAN_LOCAL_MCP_CONFIG` | `ATLASSIAN_LOCAL_MCP_CONFIG` |
| **첨부파일 허용 루트** | `~/.mcp-atlassian/files/` | `%USERPROFILE%\.mcp-atlassian\files\` |
| **백그라운드 서비스 관리자** | `launchd` | 작업 스케줄러 (`AtlassianLocalMCP`) |
| **비밀값 저장소** | macOS Keychain | Windows Credential Manager |

---

## 보안 모델 요약

| 보안 계층 | 적용 방식 |
| --- | --- |
| **네트워크 격리** | `127.0.0.1`(루프백) 전용 바인딩으로 외부 네트워크 접근 차단 |
| **시크릿·토큰 보호** | Client Secret은 OS 보안 저장소(Keychain / Credential Manager)에 저장하고, OAuth 토큰은 전용 토큰 파일(`~/.mcp-atlassian/oauth-<client_id>.json`) 또는 OS 보안 저장소 폴백으로 관리 (`config.toml` 평문 저장 배제) |
| **최소 권한 프로파일** | `standard`(60개 도구 / 25개 스코프, 파괴적 도구 6개 제외) 및 `readonly`(37개 도구 / 17개 스코프) 제공 |
| **첨부파일 Path Guard** | 지정된 허용 루트(`~/.mcp-atlassian/files/` 또는 `%USERPROFILE%\.mcp-atlassian\files\`) 외 경로 접근 차단 |

---

## 상세 문서

전체 문서 인덱스는 [docs/index.md](docs/index.md)에서 확인할 수 있습니다.

- [OAuth 2.0 (3LO) 앱 설정 및 스코프 가이드](docs/oauth-3lo-setup.md)
- [운영, 클라이언트 연결 및 트러블슈팅 가이드](docs/operations-and-troubleshooting.md)
