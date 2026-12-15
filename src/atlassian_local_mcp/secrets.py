"""OS 자격 증명 저장소(macOS Keychain / Windows Credential Manager) 래퍼."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, NoKeyringError, PasswordDeleteError

KEYRING_SERVICE = "atlassian-local-mcp"


class SecretStorageError(RuntimeError):
    """OS 자격 증명 저장소 접근 실패 시 발생하는 예외."""


def _secret_account_name(client_id: str) -> str:
    """client_id별 자격 증명 계정 키를 생성한다."""
    cleaned = client_id.strip()
    if not cleaned:
        raise SecretStorageError("client_id가 비어 있어 시크릿 키를 조회할 수 없습니다.")
    return f"oauth-client-secret:{cleaned}"


def get_client_secret(client_id: str) -> str | None:
    """OS 자격 증명 저장소에서 OAuth Client Secret을 조회한다."""
    account = _secret_account_name(client_id)
    try:
        return keyring.get_password(KEYRING_SERVICE, account)
    except NoKeyringError as exc:
        raise SecretStorageError(
            "사용 가능한 OS 자격 증명 저장소(keyring 백엔드)를 찾을 수 없습니다. "
            "macOS Keychain 또는 Windows Credential Manager 상태를 확인하세요."
        ) from exc
    except KeyringError as exc:
        raise SecretStorageError(
            f"OS 자격 증명 저장소에서 Client Secret을 읽는 중 오류가 발생했습니다: {exc}"
        ) from exc


def set_client_secret(client_id: str, secret: str) -> None:
    """OS 자격 증명 저장소에 OAuth Client Secret을 저장한다."""
    cleaned_secret = secret.strip()
    if not cleaned_secret:
        raise SecretStorageError("저장할 Client Secret 값이 비어 있습니다.")

    account = _secret_account_name(client_id)
    try:
        keyring.set_password(KEYRING_SERVICE, account, cleaned_secret)
    except NoKeyringError as exc:
        raise SecretStorageError(
            "사용 가능한 OS 자격 증명 저장소(keyring 백엔드)를 찾을 수 없습니다. "
            "macOS Keychain 또는 Windows Credential Manager 상태를 확인하세요."
        ) from exc
    except KeyringError as exc:
        raise SecretStorageError(
            f"OS 자격 증명 저장소에 Client Secret을 저장하는 중 오류가 발생했습니다: {exc}"
        ) from exc


def delete_client_secret(client_id: str) -> bool:
    """OS 자격 증명 저장소에서 OAuth Client Secret을 삭제한다. 존재하지 않으면 False를 반환한다."""
    account = _secret_account_name(client_id)
    try:
        keyring.delete_password(KEYRING_SERVICE, account)
        return True
    except PasswordDeleteError:
        return False
    except NoKeyringError as exc:
        raise SecretStorageError(
            "사용 가능한 OS 자격 증명 저장소(keyring 백엔드)를 찾을 수 없습니다."
        ) from exc
    except KeyringError as exc:
        raise SecretStorageError(
            f"OS 자격 증명 저장소에서 Client Secret을 삭제하는 중 오류가 발생했습니다: {exc}"
        ) from exc
