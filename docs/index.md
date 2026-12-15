# 문서 인덱스

`atlassian-local-mcp` 설치, OAuth 2.0 (3LO) 앱 구성, 운영 및 장애 대응 문서 목록입니다.

## 문서 목록

| 문서 | 대상 | 주요 내용 |
| --- | --- | --- |
| [README](../README.md) | 모든 사용자 | 프로젝트 개요, 단일 로컬 HTTP 공유 서버 구조, 5단계 빠른 시작, CLI·보안 요약 |
| [OAuth 2.0 (3LO) 앱 설정 가이드](oauth-3lo-setup.md) | 최초 구축자 · 권한 변경자 | Atlassian Developer Console 앱 생성, `http://localhost:8080/callback` 등록, `standard`/`readonly` 25개 스코프 체크리스트, 재승인 절차 |
| [운영 및 트러블슈팅 가이드](operations-and-troubleshooting.md) | 일반 사용자 · 운영자 | `launchd`/작업 스케줄러 운영, AI 클라이언트(Claude/Antigravity/Codex) 연결, 첨부파일 Path Guard, `doctor` 해석 및 장애 대응표 |

---

## 상황별 빠른 체크리스트

- **처음 설치하고 연결할 때**
  - [ ] [OAuth 2.0 (3LO) 앱 설정 가이드](oauth-3lo-setup.md)에 따라 앱 생성 및 스코프 선택
  - [ ] `uv tool install --native-tls git+https://github.com/taeuk-works/atlassian-local-mcp.git` (또는 `pipx`) 설치
  - [ ] `atlassian-local-mcp init` → `atlassian-local-mcp auth` → `atlassian-local-mcp service install` 실행
  - [ ] [AI 클라이언트 연결 방법](operations-and-troubleshooting.md#2-ai-클라이언트-연결)에 따라 클라이언트 등록 후 `atlassian-local-mcp doctor` 확인
- **읽기 전용(`readonly`) ↔ 표준(`standard`) 프로파일을 전환할 때**
  - [ ] [스코프 체크리스트](oauth-3lo-setup.md#스코프-체크리스트-총-25개) 기준으로 Developer Console 권한 확인
  - [ ] `atlassian-local-mcp init --profile <standard|readonly>` 후 `atlassian-local-mcp auth` 재승인
  - [ ] `atlassian-local-mcp service restart` 및 `atlassian-local-mcp doctor` 재검증
- **연결이 실패하거나 토큰 오류가 발생할 때**
  - [ ] `atlassian-local-mcp doctor` 및 `atlassian-local-mcp logs -n 100` 확인
  - [ ] [자주 겪는 장애 대응표](operations-and-troubleshooting.md#5-자주-겪는-장애-대응표)에서 원인별 조치 수행
