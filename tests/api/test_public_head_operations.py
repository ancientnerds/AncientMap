# SPDX-License-Identifier: AGPL-3.0-only
"""Each public XML/landing route accepts GET and HEAD with separate OpenAPI ids."""

from fastapi import FastAPI

from api.routes import feeds, landing_html, sitemap


def test_public_head_operations_have_distinct_ids():
    app = FastAPI()
    for module in (landing_html, sitemap, feeds):
        app.include_router(module.router)
    paths = app.openapi()["paths"]
    ids = []
    for path in ("/home", "/not-found", "/sitemap.xml", "/stories.xml", "/research.xml"):
        assert "get" in paths[path] and "head" in paths[path]
    for operations in paths.values():
        for method in ("get", "head"):
            if method in operations:
                ids.append(operations[method]["operationId"])
    assert len(set(ids)) == len(ids)
