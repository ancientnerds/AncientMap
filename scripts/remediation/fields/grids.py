"""Grid references as a point: OSGB, UTM, Gauss-Krueger and Moroccan Lambert (lane wd5s, campaign of 2026-12-21).

British registers print an Ordnance Survey reference (`SE7060407233`, `SP 78865 91693`,
`SJ 569 091`), Latin American and Mediterranean ones a UTM easting and northing (`19L 192420
8504473`, `8 181 271 N, 763 804 E`). `points.quote_point` refuses both, and with them the best source
such a site has. They are read here with `pyproj`:

* an OSGB reference needs its two letters and at least two figures each way (a 1 km square); the
  point is the middle of the square;
* a UTM pair states its zone, or its zone is the one of the point it is checked against. A letter
  after the zone number is a latitude band to some writers and `S` for the southern hemisphere to
  others. Every reading a quote allows is offered and `nearest` takes the one next to the point it is
  checked against: two readings of one pair lie hundreds of kilometres apart, so none can pass for
  the other within `answers.KEEP_KM`. The datum is read as WGS84: an older one (PSAD56, ED50) shifts
  the point by a few hundred metres, less than that distance;
* a Gauss-Krueger pair is two numbers of seven figures, the easting with its zone in front
  (`8522404, 4578685`: zone 8). The zone is one of 6 degrees on Pulkovo 1942 (the former Soviet
  Union and its neighbours) or, from 2 to 5, one of 3 degrees on the German datum: both are offered;
* a `CL.` pair of French archaeology in Morocco (`CL. 470,5-401,1`: "coordonnées Lambert" in
  kilometres) lies in the Lambert zone Nord Maroc or Sud Maroc: both are offered.

The Irish grid (one letter) is not read.

    grids.py --near "LAT, LON" "REFERENCE"      the reference in decimal degrees, for the agents
"""

from __future__ import annotations

import argparse
import functools
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from pyproj import Transformer

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from bcases.web_witness import Rejected, normalise  # noqa: E402

from pipeline.utils.geo import haversine_distance  # noqa: E402

#: Two letters and the figures, as a pair ("SP 78865 91693") or one run ("SE7060407233").
_OSGB = re.compile(r"(?<![^\W_])([HNOST][A-HJ-Z])\s?(?:(\d{2,5})\s(\d{2,5})|(\d{4,10}))(?![^\W_])")
_LETTERS = "ABCDEFGHJKLMNOPQRSTUVWXYZ"  # the grid's alphabet has no I
_ZONE = re.compile(
    r"\b(?i:zone|zona|huso|utm)\s*:?\s*(?P<named>\d{1,2})\s?(?P<named_band>[C-HJ-NP-X])?(?![^\W_])"
    r"|(?<![\w.,])(?P<zone>\d{1,2})\s?(?P<band>[C-HJ-NP-X])(?![^\W_])"
)
_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:[ .,'’]\d{3})+|\d+)(?:[.,]\d{1,2})?(?!\d)")
#: Metres a UTM easting and northing can have; the smaller numbers beside them (an altitude, a zone)
#: are neither.
_EASTINGS, _NORTHINGS = range(100_000, 900_000), range(100_000, 10_000_000)
#: The EPSG codes of a Gauss-Krueger zone: Pulkovo 1942 (28402 to 28432) and DHDN (31466 to 31469).
_PULKOVO, _DHDN = {z: 28_400 + z for z in range(2, 33)}, {z: 31_464 + z for z in range(2, 6)}
#: Easting and northing in kilometres on the Moroccan 1:50 000 sheets, as the BAM and Euzennat cite them.
_MOROCCO = re.compile(r"\bCL\.?\s*(\d{3},\d{1,2})\s?-\s?(\d{3},\d{1,2})(?![\d,])")
_MOROCCAN_ZONES = (26191, 26192)
Candidate = tuple[float, float, float]


@functools.cache
def _to_degrees(epsg: int) -> Transformer:
    return Transformer.from_crs(epsg, 4326, always_xy=True)


def _osgb(text: str) -> list[Candidate]:
    out = []
    for square, first, second, figures in _OSGB.findall(text):
        if figures:
            first, second = figures[: len(figures) // 2], figures[len(figures) // 2 :]
        if len(first) != len(second):
            continue
        step = 10.0 ** (5 - len(first))
        major, minor = (_LETTERS.index(letter) for letter in square)
        east = ((major - 2) % 5) * 5 + minor % 5
        north = 19 - (major // 5) * 5 - minor // 5
        x = east * 100_000 + int(first) * step + step / 2
        y = north * 100_000 + int(second) * step + step / 2
        lon, lat = _to_degrees(27700).transform(x, y)
        out.append((lat, lon, step))
    return out


def _utm(text: str, near: tuple[float, float]) -> list[Candidate]:
    zone = _ZONE.search(text)
    band = ""
    number = int((near[1] + 180) // 6) + 1
    if zone is not None:
        number = int(zone["named"] or zone["zone"])
        band = zone["named_band"] or zone["band"] or ""
        text = text[: zone.start()] + " " + text[zone.end() :]
    if not 1 <= number <= 60:
        return []
    metres = [int(re.sub(r"\D", "", found)) for found in _NUMBER.findall(text)]
    metres = [value for value in metres if value >= _EASTINGS.start]
    if len(metres) != 2:
        return []
    # a letter before N is a southern band; "S" is a northern one or "south", none says nothing
    hemispheres = (False, True) if band in ("", "S") else (band < "N",)
    out = []
    for east, north in (metres, metres[::-1]):
        if east in _EASTINGS and north in _NORTHINGS:
            for southern in hemispheres:
                lon, lat = _to_degrees((32700 if southern else 32600) + number).transform(
                    east, north
                )
                out.append((lat, lon, 1.0))
    return out


def _gauss_krueger(text: str) -> list[Candidate]:
    metres = [int(re.sub(r"\D", "", found)) for found in _NUMBER.findall(text)]
    metres = [value for value in metres if value >= 1_000_000]
    if len(metres) != 2:
        return []
    out = []
    for east, north in (metres, metres[::-1]):
        zone, easting = divmod(east, 1_000_000)
        if easting in _EASTINGS and north in _NORTHINGS:
            for epsg in (codes[zone] for codes in (_PULKOVO, _DHDN) if zone in codes):
                lon, lat = _to_degrees(epsg).transform(east, north)
                out.append((lat, lon, 1.0))
    return out


def _moroccan_lambert(text: str) -> list[Candidate]:
    found = _MOROCCO.findall(text)
    if len(found) != 1:
        return []
    east, north = (float(value.replace(",", ".")) * 1000 for value in found[0])
    step = 1000.0 / 10 ** len(found[0][0].split(",")[1])
    out = []
    for epsg in _MOROCCAN_ZONES:
        lon, lat = _to_degrees(epsg).transform(east, north)
        out.append((lat, lon, step))
    return out


def nearest(text: str, near: tuple[float, float]) -> Candidate:
    """`(lat, lon, step in metres)` of the one reference `text` holds, in the reading that lies
    next to `near`; `Rejected` when it holds none or more than one."""
    text = normalise(text)
    british = _osgb(text)
    if len(british) > 1:
        raise Rejected("grid-reference", f"{text!r} holds {len(british)} grid references, not one")
    found = british or _moroccan_lambert(text) or [*_utm(text, near), *_gauss_krueger(text)]
    if not found:
        raise Rejected(
            "grid-reference",
            f"{text!r} holds no OSGB, UTM, Gauss-Krueger or Moroccan Lambert reference this reads",
        )
    return min(found, key=lambda c: haversine_distance(c[0], c[1], near[0], near[1]))


def distance_km(text: str, value: tuple[float, float]) -> float:
    """How far the reference of a quote lies from `value`, less half the diagonal of its square."""
    lat, lon, step = nearest(text, value)
    slack = step * 2**0.5 / 2 / 1000 if step > 1 else 0.0
    return max(0.0, haversine_distance(lat, lon, value[0], value[1]) - slack)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="An OSGB, UTM, Gauss-Krueger or Moroccan Lambert reference in decimal degrees.")
    parser.add_argument("--near", required=True, help='the stored point, "lat, lon"')
    parser.add_argument("reference")
    args = parser.parse_args(argv)
    lat, lon = (float(part) for part in args.near.split(","))
    try:
        found = nearest(args.reference, (lat, lon))
    except Rejected as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    off = haversine_distance(found[0], found[1], lat, lon)
    print(f"{found[0]:.6f}, {found[1]:.6f}  ({off:.2f} km from the given point)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
