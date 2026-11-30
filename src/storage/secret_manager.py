import keyring
from keyring.errors import PasswordDeleteError

SERVICE_NAME = "StudyRagNote"


def set_api_key(provider: str, api_key: str) -> None:
    cleaned = api_key.strip()
    if not cleaned:
        delete_api_key(provider)
        return
    keyring.set_password(SERVICE_NAME, provider, cleaned)


def get_api_key(provider: str) -> str:
    value = keyring.get_password(SERVICE_NAME, provider)
    return value or ""


def delete_api_key(provider: str) -> None:
    try:
        keyring.delete_password(SERVICE_NAME, provider)
    except PasswordDeleteError:
        pass