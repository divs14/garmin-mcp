"""
One-time interactive login for Garmin Connect.

Run this once (`garmin-mcp-login`) to authenticate with email, password,
and optional MFA. OAuth tokens are persisted to ~/.garminconnect so the
long-running MCP server never needs to handle credentials.

The password never reaches the server process — this is the single best
security decision in the codebase.
"""

import getpass
import os
import sys
from pathlib import Path

from garminconnect import Garmin


def main() -> None:
    token_dir = Path(
        os.environ.get("GARMINTOKENS", "~/.garminconnect")
    ).expanduser()
    token_dir.mkdir(parents=True, exist_ok=True)

    is_cn = os.environ.get("GARMIN_IS_CN", "").lower() in ("1", "true", "yes")

    email = os.environ.get("GARMIN_EMAIL") or input("Garmin email: ").strip()
    password = os.environ.get("GARMIN_PASSWORD") or getpass.getpass("Garmin password: ")

    client = Garmin(
        email=email,
        password=password,
        is_cn=is_cn,
        prompt_mfa=lambda: input("Garmin MFA code: ").strip(),
    )
    client.login(str(token_dir))

    # Older library versions only persist tokens when asked explicitly.
    if not any(token_dir.iterdir()) and hasattr(client, "garth"):
        client.garth.dump(str(token_dir))

    print(f"Login successful. Tokens saved to {token_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
