"""HTTP client for a Wake Hub server. The token is never logged."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from aiohttp import ClientError, ClientTimeout

_LOGGER = logging.getLogger(__name__)


class WakeHubAuthError(Exception):
    """The access token was rejected."""


class WakeHubConnectionError(Exception):
    """Wake Hub did not answer."""


class WakeHubError(Exception):
    """Wake Hub returned an error for one request."""


class WakeHubClient:
    """Call the Wake Hub REST API."""

    def __init__(self, session, url: str, token: str) -> None:
        self._session = session
        self._url = url.rstrip("/")
        self._token = token

    def __repr__(self) -> str:
        return f"WakeHubClient({self._url})"

    async def get(self, path: str) -> Any:
        return await self._request("get", path)

    async def post(self, path: str, body: dict[str, Any] | None, *, timeout: float = 30) -> Any:
        return await self._request("post", path, body, timeout=timeout)

    async def _request(self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float = 30) -> Any:
        # The bearer token stays in the header and out of log lines.
        try:
            async with self._session.request(
                method,
                f"{self._url}{path}",
                headers={"Authorization": f"Bearer {self._token}", "Accept": "application/json"},
                json=body,
                timeout=ClientTimeout(total=timeout),
            ) as response:
                if response.status == 401:
                    raise WakeHubAuthError
                if response.status >= 400:
                    raise WakeHubError(f"Wake Hub returned {response.status} for {path}")
                if response.status == 204:
                    _LOGGER.debug("Wake Hub %s %s -> %s", method, path, response.status)
                    return None
                _LOGGER.debug("Wake Hub %s %s -> %s", method, path, response.status)
                return await response.json()
        except (WakeHubAuthError, WakeHubError):
            raise
        except (ClientError, TimeoutError, asyncio.TimeoutError) as exc:
            _LOGGER.debug("Wake Hub did not answer %s (%s)", path, type(exc).__name__)
            raise WakeHubConnectionError from None
