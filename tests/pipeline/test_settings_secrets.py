# SPDX-License-Identifier: AGPL-3.0-only
"""A printed settings object or a failing assertion must not show a key.

The instances hold dummy values only, and the assertions name fields, never values.
"""

import pytest
from pydantic_settings import BaseSettings

from pipeline import config
from pipeline.lyra.config import LyraSettings

#: A field is a secret when one of these words is part of its name (max_tokens is a count).
SECRET_WORDS = {"key", "secret", "token", "password"}

CLASSES = [
    LyraSettings,
    *(
        c
        for c in vars(config).values()
        if isinstance(c, type) and issubclass(c, BaseSettings) and c is not BaseSettings
    ),
]


def _secret_fields(cls):
    named = [n for n in cls.model_fields if SECRET_WORDS & set(n.split("_"))]
    # The proxy address carries user:password for a proxy that asks for them.
    return named + [n for n in cls.model_fields if n == "proxy_url"]


def test_every_settings_class_is_covered():
    assert {c.__name__ for c in CLASSES} >= {"LyraSettings", "DatabaseSettings", "APISettings"}
    assert set(_secret_fields(LyraSettings)) == {
        "anthropic_api_key",
        "webshare_password",
        "youtube_api_key",
        "minimax_api_key",
        "proxy_url",
    }
    assert "max_tokens" not in _secret_fields(LyraSettings)


@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_no_field_with_a_secret_name_is_printed(cls):
    assert [n for n in _secret_fields(cls) if cls.model_fields[n].repr] == []


@pytest.mark.parametrize("show", [repr, str], ids=["repr", "str"])
@pytest.mark.parametrize("cls", CLASSES, ids=lambda c: c.__name__)
def test_a_printed_settings_object_shows_no_secret(cls, show):
    dummies = {name: f"dummy-{name}-value" for name in _secret_fields(cls)}
    settings = cls(_env_file=None, **dummies)
    printed = show(settings)
    assert [name for name, value in dummies.items() if value in printed] == []
    # The callers still read the plain string.
    assert [name for name, value in dummies.items() if getattr(settings, name) != value] == []


def test_the_combined_settings_do_not_print_the_secrets_of_their_parts():
    combined = config.Settings(
        _env_file=None,
        database=config.DatabaseSettings(_env_file=None, password="dummy-database-value"),
        api=config.APISettings(_env_file=None, secret_key="dummy-api-value"),
    )
    printed = f"{combined!r} {combined}"
    assert not [part for part in ("database", "api") if f"dummy-{part}-value" in printed]
