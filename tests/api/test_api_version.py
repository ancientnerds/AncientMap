# SPDX-License-Identifier: AGPL-3.0-only
"""The OpenAPI document, the health answer and the package name the same version."""

import asyncio

import api
from api.main import app, root


def test_every_place_names_the_same_version():
    health = asyncio.run(root())
    assert (app.version, health["version"], api.__version__) == ("1.1.0",) * 3
