"""API keys in Windows Credential Manager."""

from __future__ import annotations

import keyring
from keyring.errors import KeyringError, PasswordDeleteError

from ..domain.models import StudioError

SERVICE = "Fab Voice Studio"


class Secrets:
    def get(self, engine: str) -> str | None:
        try:
            return keyring.get_password(SERVICE, engine)
        except KeyringError:
            return None

    def set(self, engine: str, value: str) -> None:
        try:
            keyring.set_password(SERVICE, engine, value.strip())
        except KeyringError:
            raise StudioError("Windows Credential Manager did not accept the key.") from None

    def remove(self, engine: str) -> None:
        try:
            keyring.delete_password(SERVICE, engine)
        except PasswordDeleteError:
            pass

    def hint(self, engine: str) -> str:
        value = self.get(engine)
        return f"ends in {value[-4:]}" if value and len(value) >= 12 else "saved" if value else ""
