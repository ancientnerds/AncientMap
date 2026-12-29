# SPDX-License-Identifier: AGPL-3.0-only
"""Keep source-specific numeric conventions when sharing conversions."""

from unittest.mock import Mock

import pytest

from pipeline.config import settings
from pipeline.ingesters import (
    HolVolIngester,
    NCEITsunamiObservationsIngester,
    NomismaIngester,
    OSMHistoricIngester,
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


@pytest.mark.parametrize(
    ("start_date", "year"),
    [
        ("280-260 BC", -280),
        ("1900 BC", -1900),
        ("1300 BC..700 BC", -1300),
        ("150 AD", 150),
        ("-0373", -373),
        ("-30", -30),
        ("-8000-01-01", -8000),
        ("1330", 1330),
        ("43", 43),
        ("1998-09-09", 1998),
        ("1793-7-6", 1793),
        ("1746-1748", 1746),
        ("1913 - 1919", 1913),
        ("1481-1495?", 1481),
        # The first number is a day, a month or a century, or its era is not one we read.
        ("01-01-1783", None),
        ("15-09-2017", None),
        ("7.2019", None),
        ("1905_05_07", None),
        ("12-13th Century (?)", None),
        ("40-41 A.C", None),
        ("250-40 v.Chr.", None),
        ("C15", None),
        ("", None),
    ],
)
def test_osm_start_date_is_a_year_or_missing(start_date, year):
    """Every value but the empty one is taken from the local OSM file."""
    site = OSMHistoricIngester(session=Mock())._parse_element(
        {"type": "node", "id": 1, "lat": 41, "lon": 12, "tags": {"start_date": start_date}}
    )
    assert site.period_start == year
