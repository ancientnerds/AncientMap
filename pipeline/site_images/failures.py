"""Image requests that failed during a run.

A run goes on with the other sites after a failed request, because one lost lookup must not cost
the rest of a long run. It then ends in an error, so that a provider that did not answer is never
taken for one that has no image.
"""

import httpx
from loguru import logger

from pipeline.utils.http import HTTPError

#: What a request to an image provider can raise: the connection, a refusal, an unreadable answer.
REQUEST_ERRORS = (httpx.HTTPError, HTTPError, ValueError)


class RequestFailures:
    """Collects the failed requests of one run."""

    def __init__(self) -> None:
        self._messages: list[str] = []

    def add(self, request: str, error: Exception) -> None:
        logger.warning(f"{request} failed: {error}")
        self._messages.append(f"{request}: {error}")

    def raise_if_any(self) -> None:
        """End the run in an error once its results are stored."""
        if self._messages:
            raise RuntimeError(
                f"{len(self._messages)} failed image request(s), the first: {self._messages[0]}"
            )
