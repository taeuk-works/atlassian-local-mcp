"""secrets 모듈 단위 테스트."""

from __future__ import annotations

import pytest
from keyring.errors import KeyringError, NoKeyringError, PasswordDeleteError

from atlassian_local_mcp.secrets import (
    KEYRING_SERVICE,
    SecretStorageError,
    delete_client_secret,
    get_client_secret,
    set_client_secret,
)


def test_secret_crud_with_mocked_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    """keyring 저장·조회·삭제 정상 흐름을 검증한다."""
    store: dict[tuple[str, str], str] = {}

    def fake_set(service: str, username: str, password: str) -> None:
        store[(service, username)] = password

    def fake_get(service: str, username: str) -> str | None:
        return store.get((service, username))

    def fake_delete(service: str, username: str) -> None:
        if (service, username) not in store:
            raise PasswordDeleteError("not found")
        del store[(service, username)]

    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.set_password", fake_set)
    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.get_password", fake_get)
    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.delete_password", fake_delete)

    assert get_client_secret("demo-client") is None
    set_client_secret("demo-client", "  secret-value  ")
    assert store[(KEYRING_SERVICE, "oauth-client-secret:demo-client")] == "secret-value"
    assert get_client_secret("demo-client") == "secret-value"

    assert delete_client_secret("demo-client") is True
    assert delete_client_secret("demo-client") is False


def test_secret_validation_and_keyring_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    """빈 입력 및 keyring 백엔드 예외가 SecretStorageError로 변환되는지 검증한다."""
    with pytest.raises(SecretStorageError, match="client_id"):
        get_client_secret("   ")

    with pytest.raises(SecretStorageError, match="비어 있습니다"):
        set_client_secret("demo-client", "  ")

    def raise_no_keyring(*_args: object, **_kwargs: object) -> None:
        raise NoKeyringError("no backend")

    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.get_password", raise_no_keyring)
    with pytest.raises(SecretStorageError, match="백엔드"):
        get_client_secret("demo-client")

    def raise_generic(*_args: object, **_kwargs: object) -> None:
        raise KeyringError("locked")

    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.set_password", raise_generic)
    with pytest.raises(SecretStorageError, match="저장하는 중 오류"):
        set_client_secret("demo-client", "secret")

    monkeypatch.setattr("atlassian_local_mcp.secrets.keyring.delete_password", raise_generic)
    with pytest.raises(SecretStorageError, match="삭제하는 중 오류"):
        delete_client_secret("demo-client")
