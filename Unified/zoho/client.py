"""
Thin wrapper around Zoho Creator's REST API.

Mirrors the verbs the LocalToZoho listeners used (insert / update / delete /
lookup-by-criteria) but handles 401s by force-refreshing the token once.
Each method returns the parsed JSON body; transient failures are signalled
by raising ZohoTransientError so the worker can re-queue with backoff.
"""

import os
from typing import Any, Dict, List, Optional

import httpx
import requests

from .auth import ZohoAuth
from .rate_limit import RateLimiter, aacquire


ZOHO_OWNER    = os.environ.get("ZOHO_OWNER",    "alpha1.abdullah771")
ZOHO_APP      = os.environ.get("ZOHO_APP",      "carton")
ZOHO_BASE_URL = os.environ.get(
    "ZOHO_BASE_URL",
    f"https://creator.zoho.com/api/v2/{ZOHO_OWNER}/{ZOHO_APP}",
)


class ZohoTransientError(Exception):
    """Network / 5xx / rate-limit. Worker should retry with backoff."""


class ZohoPermanentError(Exception):
    """4xx other than 401. Worker should mark DEAD after threshold."""


class ZohoClient:
    def __init__(self, auth: Optional[ZohoAuth] = None,
                 base_url: str = ZOHO_BASE_URL,
                 limiter: Optional[RateLimiter] = None):
        self.auth = auth or ZohoAuth()
        self.base_url = base_url
        self.limiter = limiter

    # ------------------------------------------------------------------
    def _request(self, method: str, url: str, **kw) -> Dict[str, Any]:
        headers = kw.pop("headers", {}) or {}
        headers.update(self.auth.auth_header())
        if self.limiter is not None:
            self.limiter.acquire()
        try:
            r = requests.request(method, url, headers=headers, timeout=30, **kw)
        except requests.RequestException as exc:
            raise ZohoTransientError(f"network: {exc}") from exc

        if r.status_code == 401:
            # Token expired / revoked: force refresh once and retry.
            headers.update({"Authorization":
                            "Zoho-oauthtoken " + self.auth.get_access_token(force_refresh=True)})
            if self.limiter is not None:
                self.limiter.acquire()
            try:
                r = requests.request(method, url, headers=headers, timeout=30, **kw)
            except requests.RequestException as exc:
                raise ZohoTransientError(f"network on retry: {exc}") from exc

        if r.status_code >= 500 or r.status_code == 429:
            raise ZohoTransientError(f"{r.status_code}: {r.text[:300]}")

        try:
            body = r.json()
        except ValueError:
            raise ZohoPermanentError(f"non-json {r.status_code}: {r.text[:300]}")

        return body

    # ------------------------------------------------------------------
    # Verbs used by the worker
    # ------------------------------------------------------------------
    def insert(self, form: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/form/{form}"
        return self._request("POST", url, json={"data": payload})

    def update(self, report: str, zoho_id: str,
               payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/report/{report}/{zoho_id}"
        return self._request("PATCH", url, json={"data": payload})

    def delete(self, report: str, zoho_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/report/{report}/{zoho_id}"
        return self._request("DELETE", url)

    def lookup(self, report: str, criteria: str,
               max_records: int = 1) -> List[Dict[str, Any]]:
        """
        Run a criteria query against a report. Returns the records list
        (possibly empty). Used as fallback when ZOHO_MAP has no entry.
        """
        url = f"{self.base_url}/report/{report}"
        body = self._request("GET", url, params={
            "criteria":    criteria,
            "max_records": max_records,
        })
        if body.get("code") != 3000:
            return []
        return body.get("data", []) or []


# =====================================================================
# Async variant — used by the realtime worker pool and async backfill.
# Same verbs, same return shape; HTTP via httpx.AsyncClient with HTTP/2
# keep-alive. RateLimiter may be a Manager-proxy; aacquire() bridges it
# through a thread executor so it never blocks the event loop.
# =====================================================================
class AsyncZohoClient:
    def __init__(self, auth: Optional[ZohoAuth] = None,
                 base_url: str = ZOHO_BASE_URL,
                 limiter=None,
                 http2: bool = True):
        self.auth     = auth or ZohoAuth()
        self.base_url = base_url
        self.limiter  = limiter
        self._client  = httpx.AsyncClient(http2=http2, timeout=30.0)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        await self.aclose()

    # ------------------------------------------------------------------
    async def _request(self, method: str, url: str, **kw) -> Dict[str, Any]:
        headers = kw.pop("headers", {}) or {}
        headers.update(self.auth.auth_header())
        await aacquire(self.limiter)
        try:
            r = await self._client.request(method, url, headers=headers, **kw)
        except httpx.HTTPError as exc:
            raise ZohoTransientError(f"network: {exc}") from exc

        if r.status_code == 401:
            headers.update({"Authorization":
                            "Zoho-oauthtoken " + self.auth.get_access_token(force_refresh=True)})
            await aacquire(self.limiter)
            try:
                r = await self._client.request(method, url, headers=headers, **kw)
            except httpx.HTTPError as exc:
                raise ZohoTransientError(f"network on retry: {exc}") from exc

        if r.status_code >= 500 or r.status_code == 429:
            raise ZohoTransientError(f"{r.status_code}: {r.text[:300]}")

        try:
            body = r.json()
        except ValueError:
            raise ZohoPermanentError(f"non-json {r.status_code}: {r.text[:300]}")
        return body

    # ------------------------------------------------------------------
    async def insert(self, form: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/form/{form}"
        return await self._request("POST", url, json={"data": payload})

    async def update(self, report: str, zoho_id: str,
                     payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}/report/{report}/{zoho_id}"
        return await self._request("PATCH", url, json={"data": payload})

    async def delete(self, report: str, zoho_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/report/{report}/{zoho_id}"
        return await self._request("DELETE", url)

    async def lookup(self, report: str, criteria: str,
                     max_records: int = 1) -> List[Dict[str, Any]]:
        url = f"{self.base_url}/report/{report}"
        body = await self._request("GET", url, params={
            "criteria":    criteria,
            "max_records": max_records,
        })
        if body.get("code") != 3000:
            return []
        return body.get("data", []) or []


def is_success(body: Dict[str, Any]) -> bool:
    """Zoho Creator success code is 3000."""
    return isinstance(body, dict) and body.get("code") == 3000


def extract_id(body: Dict[str, Any]) -> Optional[str]:
    """For POST /form/<X> responses."""
    if not is_success(body):
        return None
    data = body.get("data") or {}
    if isinstance(data, list) and data:
        data = data[0]
    if isinstance(data, dict):
        return data.get("ID")
    return None
