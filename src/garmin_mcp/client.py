"""
Auth boundary and lazy singleton for the Garmin Connect client.

The server never touches a password. It loads persisted OAuth tokens
from ~/.garminconnect (or $GARMINTOKENS) that were saved by a prior
run of `garmin-mcp-login`. The client is created lazily on first tool
call and cached for the lifetime of the process.
"""

import os
from pathlib import Path

from garminconnect import Garmin

TOKEN_DIR = Path(os.environ.get("GARMINTOKENS", "~/.garminconnect")).expanduser()

_client: Garmin | None = None


class NotLoggedInError(RuntimeError):
    """Raised when no saved Garmin session is available."""


def get_client() -> Garmin:
    """Return the cached, authenticated Garmin client (creating it on first use)."""
    global _client
    if _client is not None:
        return _client

    if not TOKEN_DIR.exists():
        raise NotLoggedInError(
            "No saved Garmin session found. "
            "Run `garmin-mcp-login` once to authenticate interactively."
        )

    client = Garmin()
    try:
        client.login(str(TOKEN_DIR))  # token-only login, no password
    except Exception as exc:
        raise NotLoggedInError(
            f"Saved Garmin session could not be used ({exc}). "
            "Run `garmin-mcp-login` again to refresh tokens."
        ) from exc

    _client = client
    return client
