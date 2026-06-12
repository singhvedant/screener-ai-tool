"""Session persistence and login flow for screener.in."""

from __future__ import annotations

import json
import logging
import os
import stat
from pathlib import Path
from typing import TYPE_CHECKING

from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from .client import ScreenerClient

logger = logging.getLogger("screener_ai.auth")

DEFAULT_STATE_DIR = Path("~/.screener-ai").expanduser()

_SESSION_FILENAME = "session.json"


class SessionStore:
    """Persists cookies to ``state_dir/session.json`` with restrictive permissions."""

    def __init__(self, state_dir: Path | None = None) -> None:
        self.state_dir = (state_dir or DEFAULT_STATE_DIR).expanduser()

    @property
    def path(self) -> Path:
        return self.state_dir / _SESSION_FILENAME

    def load(self) -> dict[str, str]:
        """Load persisted cookies, returning an empty dict if none exist or on error."""
        if not self.path.exists():
            return {}
        try:
            with self.path.open("r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            logger.warning("Failed to read session store at %s", self.path)
            return {}
        if not isinstance(data, dict):
            return {}
        return {str(k): str(v) for k, v in data.items()}

    def save(self, cookies: dict[str, str]) -> None:
        """Persist ``cookies`` to disk, creating the state dir and chmod'ing 0600."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as fh:
            json.dump(cookies, fh)
        os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)

    def clear(self) -> None:
        """Remove the persisted session file, if it exists."""
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


def has_session(store: SessionStore) -> bool:
    """Return ``True`` if a persisted session with a ``sessionid`` cookie exists."""
    cookies = store.load()
    return "sessionid" in cookies


async def login(client: ScreenerClient, email: str, password: str) -> bool:
    """Log in to screener.in, persisting cookies on success.

    Performs the CSRF dance: ``GET /login/`` to obtain the ``csrftoken``
    cookie and the ``csrfmiddlewaretoken`` form field, then ``POST /login/``
    with form-encoded credentials. Returns ``True`` if a ``sessionid`` cookie
    is present afterwards, ``False`` otherwise. Never logs credentials.
    """
    http = client._http  # noqa: SLF001 - internal collaboration within package
    rate_limiter = client._rate_limiter  # noqa: SLF001

    login_url = f"{client.BASE}/login/"

    await rate_limiter.acquire()
    resp = await http.get(login_url, follow_redirects=True)
    soup = BeautifulSoup(resp.text, "lxml")
    token_input = soup.find("input", attrs={"name": "csrfmiddlewaretoken"})
    csrf_token = token_input.get("value") if token_input is not None else None
    if not csrf_token:
        csrf_token = http.cookies.get("csrftoken")
    if not csrf_token:
        logger.warning("Could not locate csrfmiddlewaretoken/csrftoken for login")
        return False

    form_data = {
        "username": email,
        "password": password,
        "csrfmiddlewaretoken": csrf_token,
    }
    headers = {"Referer": f"{client.BASE}/login/"}

    await rate_limiter.acquire()
    await http.post(login_url, data=form_data, headers=headers, follow_redirects=True)

    if "sessionid" in http.cookies:
        client._session_store.save(dict(http.cookies))  # noqa: SLF001
        logger.info("Login successful")
        return True

    logger.info("Login failed: no sessionid cookie present")
    return False


__all__ = [
    "DEFAULT_STATE_DIR",
    "SessionStore",
    "has_session",
    "login",
]
