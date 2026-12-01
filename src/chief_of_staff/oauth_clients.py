"""Which OAuth client the app uses to sign in to Google.

Google requires every app that signs people in to have an OAuth client ("Desktop app" type). In order:
  1. the client the user saved in Settings (keychain: google-oauth-client-id / -secret)
  2. COS_GOOGLE_CLIENT_ID / COS_GOOGLE_CLIENT_SECRET in the environment
  3. the client built into this copy of the app (oauth_clients.json next to this file, written by the
     build from the publisher's repository secrets and never committed)
For a Desktop-type client Google does not treat the secret as confidential: it ships inside every
installed app and the real protection is PKCE plus the loopback redirect.

Microsoft needs nothing here: the pinned Microsoft 365 connector has its own public client.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .secrets import SecretNotFound, get_secret

BUILT_IN = Path(__file__).resolve().parent / "oauth_clients.json"


@dataclass(frozen=True)
class OAuthClient:
    client_id: str
    client_secret: str
    source: str          # "settings", "environment" or "built-in"


def google_client() -> OAuthClient | None:
    try:
        return OAuthClient(get_secret("google-oauth-client-id"), get_secret("google-oauth-client-secret"), "settings")
    except SecretNotFound:
        pass
    if os.environ.get("COS_GOOGLE_CLIENT_ID") and os.environ.get("COS_GOOGLE_CLIENT_SECRET"):
        return OAuthClient(os.environ["COS_GOOGLE_CLIENT_ID"], os.environ["COS_GOOGLE_CLIENT_SECRET"], "environment")
    try:
        data = json.loads(BUILT_IN.read_text(encoding="utf-8")).get("google", {})
        if data.get("client_id") and data.get("client_secret"):
            return OAuthClient(data["client_id"], data["client_secret"], "built-in")
    except (OSError, ValueError):
        pass
    return None
