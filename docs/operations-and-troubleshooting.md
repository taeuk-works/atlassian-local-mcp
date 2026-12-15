# 운영, 클라이언트 연결 및 트러블슈팅 가이드

## 1. 백그라운드 서비스 운영 (macOS · Windows)

`atlassian-local-mcp`는 로컬 HTTP 데몬(`http://127.0.0.1:47871/mcp`)으로 상시 실행하는 것을 기본으로 합니다.

| 작업 | CLI 명령어 | macOS (`launchd`) / Windows (작업 스케줄러 `AtlassianLocalMCP`) 동작 |
| --- | --- | --- |
| 서비스 등록·시작 | `atlassian-local-mcp service install` | macOS: `launchd` LaunchAgent 등록 및 시작<br>Windows: 작업 스케줄러에 `AtlassianLocalMCP` 작업 등록 및 실행 |
| 서비스 시작 | `atlassian-local-mcp service start` | 등록된 백그라운드 서비스 시작 |
| 서비스 중지 | `atlassian-local-mcp service stop` | 실행 중인 백그라운드 서비스 중지 |
| 서비스 재시작 | `atlassian-local-mcp service restart` | 설정(`config.toml`) 변경·재인증 후 프로세스 재기동 |
| 서비스 상태 확인 | `atlassian-local-mcp service status` | 등록 여부, PID, 실행 상태 출력 |
| 서비스 제거 | `atlassian-local-mcp service uninstall` | 서비스 중지 및 OS 스케줄러/에이전트 등록 해제 |
| 로그 조회 | `atlassian-local-mcp logs -n 100 [-f\|--follow]` | 최근 100줄 로그 출력 및 `-f/--follow`로 실시간 추적 |
| 포그라운드 실행 | `atlassian-local-mcp serve [--log-file <path>] [--config <path>]` | 디버깅용 직접 실행 (`--stdio` 옵션은 단일 테스트 전용) |

> **주의 (`--stdio` 사용 제한):** 여러 AI 세션에서 `atlassian-local-mcp serve --stdio`를 동시에 띄우면 Atlassian OAuth 2.0 Refresh Token Rotation 경쟁으로 토큰이 즉시 무효화됩니다. 평소에는 반드시 `service install` 기반의 단일 HTTP 서버를 사용하세요.

### 설정 파일 경로 (`config.toml`)

| OS | 기본 경로 |
| --- | --- |
| **macOS** | `~/Library/Application Support/atlassian-local-mcp/config.toml` |
| **Windows** | `%LOCALAPPDATA%\atlassian-local-mcp\config.toml` |
| **환경변수 오버라이드** | `ATLASSIAN_LOCAL_MCP_CONFIG=/custom/path/config.toml` |

---

## 2. AI 클라이언트 연결

모든 AI 클라이언트는 `stdio` 방식이 아닌 **공유 HTTP MCP 엔드포인트(`http://127.0.0.1:47871/mcp`)** 로 연결해야 합니다. 아래 명령으로 클라이언트별 설정 스니펫을 출력할 수 있습니다.

```bash
atlassian-local-mcp client-config --client <generic|claude|antigravity|codex>
```

| 클라이언트 | 생성 명령 | 적용 방법 요약 |
| --- | --- | --- |
| **Claude Code** | `atlassian-local-mcp client-config --client claude` | 출력된 `claude mcp add` 명령 실행 또는 `~/.claude.json`의 `mcpServers`에 HTTP URL 등록 |
| **Antigravity** | `atlassian-local-mcp client-config --client antigravity` | 출력된 MCP 설정 JSON 블록을 Antigravity MCP 설정(`mcp_config.json` 등)에 병합 |
| **Codex** | `atlassian-local-mcp client-config --client codex` | 출력된 TOML 블록을 Codex 설정(`~/.codex/config.toml`)에 추가 |
| **기타 범용 클라이언트** | `atlassian-local-mcp client-config --client generic` | 출력된 URL(`http://127.0.0.1:47871/mcp`)과 HTTP(Streamable MCP) 전송 규격을 클라이언트 설정에 입력 |

연결 후 대상 사이트(예: `https://your-org.atlassian.net`)의 Confluence 스페이스(`DOCS`)나 Jira 프로젝트(`PROJ`)를 조회해 정상 동작을 확인합니다.

---

## 3. 첨부파일 Path Guard

Confluence·Jira 첨부파일 업로드 및 다운로드 도구는 Path Traversal 방지를 위해 **지정된 허용 루트 하위 경로만** 접근을 허용합니다.

| OS | 첨부파일 허용 루트 |
| --- | --- |
| **macOS** | `~/.mcp-atlassian/files/` |
| **Windows** | `%USERPROFILE%\.mcp-atlassian\files\` |

### 사용 체크리스트

- [ ] 업로드할 파일은 반드시 허용 루트 하위(예: `~/.mcp-atlassian/files/DOCS/diagram.png`)에 복사한 뒤 경로를 전달합니다.
- [ ] 허용 루트 바깥의 절대 경로(예: 임시 폴더, 바탕화면 직접 경로)는 Path Guard에 의해 거부됩니다.
- [ ] 다운로드 시에도 허용 루트 하위 경로를 저장 대상으로 지정합니다.

---

## 4. `doctor` 출력 해석

`atlassian-local-mcp doctor`는 로컬 설정부터 인증 상태, 서비스·MCP 프로토콜 응답까지 **6개 항목**을 일괄 점검합니다.

| 점검 항목 | 정상 상태 의미 | 실패 시 우선 확인 사항 |
| --- | --- | --- |
| **1. 설정 파일 (`config.toml`)** | 설정 파일 존재·구문·`cloud_id` 및 프로파일/포트 설정 유효 | `atlassian-local-mcp init` 실행 또는 `ATLASSIAN_LOCAL_MCP_CONFIG` 경로 확인 |
| **2. OAuth 시크릿 (OS 보안 저장소)** | macOS Keychain / Windows Credential Manager에서 Client Secret 조회 가능 | `init` 재실행 또는 OS 보안 저장소 잠금 해제·권한 허용 |
| **3. OAuth 토큰 (토큰 파일 · 폴백)** | `~/.mcp-atlassian/oauth-<client_id>.json`(Windows: `%USERPROFILE%\.mcp-atlassian\oauth-<client_id>.json`) 또는 OS 보안 저장소 폴백에서 토큰 로드 및 만료 잔여 시간 정상 | `atlassian-local-mcp auth` 재인증 실행 |
| **4. 첨부 디렉터리 (`~/.mcp-atlassian/files`)** | 허용 루트 디렉터리 존재 및 읽기/쓰기 권한 정상 | `~/.mcp-atlassian/files/` 또는 `%USERPROFILE%\.mcp-atlassian\files\` 생성 및 권한 확인 |
| **5. 백그라운드 서비스 상태** | `launchd` 또는 `AtlassianLocalMCP` 작업 실행 중 | `atlassian-local-mcp service status` / `service install` / `service start` |
| **6. MCP `initialize` HTTP 헬스체크** | 시스템 프록시를 우회해 `127.0.0.1:<port>/mcp`로 JSON-RPC `initialize` 요청·응답 성공 | `atlassian-local-mcp logs -n 100`으로 포트 충돌·서버 내부 예외 확인 |

---

## 5. 자주 겪는 장애 대응표

| 증상 / 오류 | 추정 원인 | 대응 절차 |
| --- | --- | --- |
| **포트 `47871` 바인딩 실패**<br>(`Address already in use`) | 다른 프로세스나 이전 좀비 프로세스가 `47871` 점유 | 1. 점유 프로세스 확인: macOS `lsof -i :47871` / Windows `netstat -ano \| findstr 47871`<br>2. 기존 프로세스 종료 후 `service restart`, 또는 `init --port <다른포트>`로 변경 |
| **`auth` 실행 시 `8080` 콜백 수신 실패** | `localhost:8080`을 다른 개발 서버가 사용 중이거나 Developer Console Callback URL 불일치 | 1. `8080` 포트를 점유한 로컬 서버를 일시 중지<br>2. Developer Console의 Callback URL이 정확히 `http://localhost:8080/callback`인지 확인 |
| **OAuth 토큰 만료 / `invalid_grant`** | 1. 장기간 미사용으로 Refresh Token 만료<br>2. `--stdio` 다중 세션 실행으로 Refresh Token Rotation 충돌 발생 | 1. 실행 중인 `--stdio` 프로세스가 있다면 모두 종료<br>2. `atlassian-local-mcp auth` 재실행 후 `atlassian-local-mcp service restart`<br>3. `atlassian-local-mcp doctor`로 정상 복구 확인 |
| **특정 Confluence/Jira 도구 호출 시 `401`/`403` 또는 권한 오류** | 1. Developer Console에서 스코프 누락<br>2. 스코프 추가 후 `auth` 재승인 미실행<br>3. `readonly` 프로파일에서 쓰기 도구 호출 | 1. `atlassian-local-mcp scopes --profile standard`와 Console 권한 대조<br>2. [재승인 절차](oauth-3lo-setup.md#권한스코프-변경-후-재승인-절차) 수행<br>3. 쓰기 작업이 필요하면 `init --profile standard` 전환 |
| **사내 프록시 / 사설 CA 인증서 오류**<br>(`CERTIFICATE_VERIFY_FAILED`) | 사내 SSL 복호화 프록시 또는 사설 루트 CA를 신뢰하지 못함 (백그라운드 서비스는 셸의 `SSL_CERT_FILE`을 상속하지 않음) | 1. 설치 시 `uv tool install --native-tls ...` 사용<br>2. 기본값(`use_system_truststore = true`)으로 OS 신뢰 저장소를 자동 신뢰하므로 macOS 키체인/Windows 인증서 저장소에 사내 루트 CA 등록 확인<br>3. 별도 PEM 파일이 필요하면 `config.toml`의 `[server]` 섹션에 `ca_bundle = "/path/to/corp-ca.pem"` 추가 후 `atlassian-local-mcp service restart` 실행 |
| **OS 보안 저장소 접근 실패** | macOS Keychain 잠금 또는 Windows Credential Manager 접근 권한/세션 문제 | 1. GUI 로그인 세션에서 터미널 실행 (원격 SSH 세션에서는 Keychain 잠금 해제 필요)<br>2. `atlassian-local-mcp init`으로 Client Secret 재저장 |
| **첨부파일 경로 거부 오류** | 허용 루트 외부 경로 지정 | 파일을 macOS `~/.mcp-atlassian/files/` 또는 Windows `%USERPROFILE%\.mcp-atlassian\files\` 하위로 이동 후 재시도 |
