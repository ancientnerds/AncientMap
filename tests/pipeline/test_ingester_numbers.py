# SPDX-License-Identifier: AGPL-3.0-only
"""Keep source-specific numeric conventions when sharing conversions."""

from unittest.mock import Mock

import pytest

from pipeline.config import settings
from pipeline.ingesters import (
    HolVolIngester,
    NCEITsunamiObservationsIngester,
    NomismaIngester,
    OXREPShipwrecksIngester,
    SeshatIngester,
)


@pytest.fixture(autouse=True)
def isolate_data(monkeypatch, tmp_path):
    monkeypatch.setattr(settings.pipeline, "data_raw_dir", tmp_path)


@pytest.mark.parametrize(
    ("source", "field"),
    [
        (NCEITsunamiObservationsIngester, "_parse_float"),
        (HolVolIngester, "_parse_float"),
        (NomismaIngester, "_parse_coord"),
        (OXREPShipwrecksIngester, "_parse_float"),
    ],
)
def test_optional_float_fields(source, field):
    parse = getattr(source(session=Mock()), field)
    for missing in (None, "", "?", "1,200"):
        assert parse(missing) is None
    assert parse(" -12.5 ") == -12.5
    assert parse("0") == 0
    assert isinstance(parse("0"), float)


@pytest.mark.parametrize("source", [NCEITsunamiObservationsIngester, HolVolIngester])
def test_numeric_measurements_keep_zero_and_truncate_fractional_integers(source):
    ingester = source(session=Mock())
    assert ingester._parse_float(0) == 0.0
    assert ingester._parse_int(0) == 0
    assert ingester._parse_int("-12.8") == -12
    assert isinstance(ingester._parse_int("-12.8"), int)
    for missing in (None, "", "?", "NaN", "1,200", []):
        assert ingester._parse_int(missing) is None
    with pytest.raises(OverflowError):
        ingester._parse_int("inf")


def test_seshat_years_and_counts_keep_csv_conventions():
    ingester = SeshatIngester(session=Mock())
    for parse in (ingester._parse_int, ingester._parse_year):
        assert parse("-1,234.9") == -1234
        assert parse("0") == 0
        assert isinstance(parse("0"), int)
        for missing in (None, "", "?", 0, "unknown"):
            assert parse(missing) is None
