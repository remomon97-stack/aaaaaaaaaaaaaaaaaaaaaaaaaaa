"""
Zoho OAuth helper.

Behavior follows LocalToZoho/1 - Auth.py but bundles the refresh logic in
a class so the worker doesn't restart-the-world every 50 minutes.

Token cache is on-disk (response.txt) so multiple worker subprocesses
spawned by the dashboard share the same access token.
"""

import json
import os
import threading
import time
from pathlib import Path
from typing import Dict

import requests

ENV_PATH      = os.environ.get("UNIFIED_ENV",      "env")
RESPONSE_PATH = os.environ.get("UNIFIED_RESPONSE", "response.txt")
ACCOUNTS_URL  = os.environ.get("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.com")

# Zoho access tokens are valid for 3600s; refresh a bit early.
REFRESH_MARGIN_SECONDS = 5 * 60


def _read_env(path: str) -> Dict[str, str]:
    """Parse the simple key=value env file used across the project."""
    out: Dict[str, str] = {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"env file not found: {path}")
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        out[k.strip()] = v.strip()
    return out


class ZohoAuth:
    """Thread-safe access-token provider with lazy refresh."""

    _lock = threading.Lock()

    def __init__(self,
                 env_path: str = ENV_PATH,
                 response_path: str = RESPONSE_PATH):
        self.env_path = env_path
        self.response_path = response_path
        self._cached_token: str = ""
        self._cached_at: float = 0.0
        # Pre-load any existing token from disk (set by a sibling process).
        self._load_from_disk()

    # ------------------------------------------------------------------
    def _load_from_disk(self) -> None:
        try:
            with open(self.response_path, "r") as fh:
                resp = json.load(fh)
            tok = resp.get("access_token")
            if tok:
                self._cached_token = tok
                # We don't trust mtime as expiry; treat as fresh-ish.
                self._cached_at = os.path.getmtime(self.response_path)
        except (FileNotFoundError, json.JSONDecodeError):
            pass

    # ------------------------------------------------------------------
    def _refresh(self) -> str:
        env = _read_env(self.env_path)
        client_id     = env.get("client_id", "").replace(" ", "")
        client_secret = env.get("client_secret", "").replace(" ", "")
        refresh_token = env.get("refresh_token", "").replace(" ", "")
        grant_type    = env.get("grant_type", "refresh_token")

        if not (client_id and client_secret and refresh_token):
            raise RuntimeError("env file missing client_id/client_secret/refresh_token")

        # The original LocalToZoho/1 - Auth.py used grant_type=authorization_code
        # with the refresh_token in the `code` field. We honor whatever the env
        # specifies so existing setups keep working.
        if grant_type == "authorization_code":
            data = {
                "grant_type":    "authorization_code",
                "client_id":     client_id,
                "client_secret": client_secret,
                "code":          refresh_token,
            }
        else:
            data = {
                "grant_type":    "refresh_token",
                "client_id":     client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
            }

        r = requests.post(f"{ACCOUNTS_URL}/oauth/v2/token", data=data, timeout=30)
        body = r.json()
        if "access_token" not in body:
            raise RuntimeError(f"Zoho auth failed: {body}")

        # Persist for sibling processes.
        with open(self.response_path, "w") as fh:
            json.dump(body, fh)

        self._cached_token = body["access_token"]
        self._cached_at    = time.time()
        return self._cached_token

    # ------------------------------------------------------------------
    def get_access_token(self, force_refresh: bool = False) -> str:
        with self._lock:
            age = time.time() - self._cached_at
            stale = age > (3600 - REFRESH_MARGIN_SECONDS)
            if force_refresh or not self._cached_token or stale:
                # If a sibling process refreshed in the meantime, prefer that.
                if not force_refresh:
                    self._load_from_disk()
                    age = time.time() - self._cached_at
                    if self._cached_token and age <= (3600 - REFRESH_MARGIN_SECONDS):
                        return self._cached_token
                self._refresh()
            return self._cached_token

    # ------------------------------------------------------------------
    def auth_header(self) -> Dict[str, str]:
        return {"Authorization": "Zoho-oauthtoken " + self.get_access_token()}


def env_optional_int(key: str, env_path: str = ENV_PATH):
    """
    Read `key` from the env file. Empty / missing / 'none' (case-insensitive)
    returns None. Otherwise returns int(value).
    """
    try:
        raw = _read_env(env_path).get(key, "")
    except FileNotFoundError:
        return None
    raw = raw.strip()
    if not raw or raw.lower() == "none":
        return None
    return int(raw)
