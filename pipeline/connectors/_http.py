# SPDX-License-Identifier: AGPL-3.0-only
"""Shared async HTTP lifecycle and per-instance request pacing for content sources."""

import asyncio

import httpx


class HttpContext:
    """Own lazy clients, leaving injected clients under their caller's control."""

    timeout: float
    rate_limit: float

    def __init__(self, http_client: httpx.AsyncClient | None):
        self._http_client = http_client
        self._owns_client = http_client is None
        self._last_request_time: float | None = None
        self._request_lock = asyncio.Lock()
        self._open_contexts = 0

    async def __aenter__(self):
        self._open_contexts += 1
        if self._owns_client:
            self._get_http_client()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Close the client with the last of the overlapping searches that share it."""
        self._open_contexts = max(0, self._open_contexts - 1)
        client = self._http_client
        if self._open_contexts == 0 and self._owns_client and client:
            self._http_client = None
            await client.aclose()

    def _get_http_client(self) -> httpx.AsyncClient:
        """Get or create HTTP client."""
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(
                timeout=self.timeout,
                follow_redirects=True,
            )
            self._owns_client = True
        return self._http_client

    async def _rate_limit(self) -> None:
        """Enforce rate limiting between requests."""
        if self.rate_limit <= 0:
            return

        async with self._request_lock:
            if self._last_request_time is not None:
                elapsed = asyncio.get_event_loop().time() - self._last_request_time
                min_interval = 1.0 / self.rate_limit
                if elapsed < min_interval:
                    await asyncio.sleep(min_interval - elapsed)

            self._last_request_time = asyncio.get_event_loop().time()


class HttpProtocol(HttpContext):
    """Protocols take per-instance configuration and expose the client as 'client'."""

    client = property(HttpContext._get_http_client)

    def __init__(self, timeout: float, rate_limit: float, http_client: httpx.AsyncClient | None):
        self.timeout = timeout
        self.rate_limit = rate_limit
        super().__init__(http_client)
