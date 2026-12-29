# SPDX-License-Identifier: AGPL-3.0-only
"""Bad sidecar replies must reach the same 502 handler as a lost connection."""

import httpx
import pytest

from api import ssr_client


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, text="renderer restarting"),
        httpx.Response(500, json=["render failed"]),
        httpx.Response(200, content=b'{"head":'),
        httpx.Response(200, json={"head": "<title>Sites</title>"}),
        httpx.Response(200, json={"head": None, "html": "<main>Sites</main>"}),
        httpx.Response(200, json={"head": "<title>Sites</title>", "html": None}),
        httpx.Response(200, json={"head": "", "html": "<main>Sites</main>"}),
        httpx.Response(200, json={"head": "<title>Sites</title>", "html": "  "}),
    ],
)
def test_invalid_renderer_reply_is_a_gateway_error(monkeypatch, response):
    transport = httpx.MockTransport(lambda request: response)
    with httpx.Client(transport=transport, base_url="http://ssr") as client:
        monkeypatch.setattr(ssr_client, "_client", client)
        with pytest.raises(ssr_client.SsrUnavailableError, match=str(response.status_code)):
            ssr_client.render_page({"type": "sitesIndex", "countries": []})
