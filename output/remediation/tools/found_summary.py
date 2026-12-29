"""Zaehlt, was der Massenlauf bisher gefunden hat - rein lesend aus den Stapelberichten.

Grund: Martin will wissen, welche Fehler in der Datenbank bisher gefunden und behoben wurden.
Kein Netz, keine Datenbank, kein Schreibzugriff: nur die Dateien der bereits gerechneten Stapel.
Ein Stapel, der gerade geschrieben wird, kann zerrissen sein - solche Dateien werden gezaehlt und
uebersprungen, nicht stillschweigend als leer behandelt.
"""

from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import lanes  # noqa: E402 - the lane's paths (default: the mass run)
from phase3 import ledger as L  # noqa: E402
from phase3 import write_stage as W  # noqa: E402

MODEL_FILE = "model.json"


def _site_id(site: object) -> str:
    value = site.get("site_id", site.get("id")) if isinstance(site, dict) else site
    if not isinstance(value, str) or not value:
        raise ValueError("missing or invalid site id")
    return value


def _review_key(report: dict) -> str:
    return "reviews" if "reviews" in report else "verdicts"


def load(path: pathlib.Path) -> dict:
    """Check the fields this summary reads before treating a report as complete."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    if path.name == MODEL_FILE:
        totals = data.get("totals")
        if not isinstance(totals, dict) or not L.is_count(totals.get("calls")):
            raise ValueError("missing or invalid totals.calls")
        sites = data.get("sites")
        if not isinstance(sites, list):
            raise ValueError("missing or invalid sites")
        data["sites"] = [_site_id(s) for s in sites]
        key = "judgements"
    else:
        key = _review_key(data)
    if not isinstance(data.get(key), list) or not all(isinstance(v, dict) for v in data[key]):
        raise ValueError(f"missing or invalid {key}")
    return data


def value_counts(items: list[dict], field: str, limit: int = 12) -> str:
    """Verteilung der Werte eines Feldes, kompakt."""
    counts = collections.Counter(str(i.get(field)) for i in items)
    return ", ".join(f"{k} {v}" for k, v in counts.most_common(limit))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="found-summary")
    parser.add_argument("--lane", default=lanes.MASS, help="which run's paths (lanes.py)")
    run = lanes.lane(parser.parse_args(argv).lane).run_dir
    batches = sorted(p for p in run.iterdir() if p.is_dir() and (p / W.INPUT_FILE).exists())
    models: dict[str, dict] = {}
    reviews: dict[str, dict] = {}
    torn: list[str] = []

    for batch in batches:
        for name, reports in ((MODEL_FILE, models), (W.REVIEW_FILE, reviews)):
            path = batch / name
            if not path.exists():  # the stage has not reported yet
                continue
            try:
                reports[batch.name] = load(path)
            except (OSError, ValueError) as exc:
                torn.append(f"{batch.name}/{name}: {exc}")

    print(
        f"Stapel: {len(batches)} | Modellbericht: {len(models)} | Pruefbericht: {len(reviews)}"
        f" | zerrissen: {len(torn)}"
    )
    if torn:
        print("  zerrissen:", ", ".join(torn[:5]))

    judgements = [j for m in models.values() for j in m["judgements"]]
    sites = {s for m in models.values() for s in m["sites"]}

    print(f"\nBewertungen (ein Eintrag = ein Feld einer Site): {len(judgements)}")
    print(f"Sites im Lauf: {len(sites)}")

    if judgements:
        print("  Felder einer Bewertung:", sorted(judgements[0].keys()))
        print("  Beispiel:", json.dumps(judgements[0], ensure_ascii=False)[:400])
        for field in sorted(judgements[0].keys()):
            values = {str(j.get(field)) for j in judgements}
            if len(values) <= 12:
                print(f"  {field}: {value_counts(judgements, field)}")

    print(f"\nKosten laut Berichten: {sum(m['totals']['calls'] for m in models.values())} Aufrufe")

    if reviews:
        sample = next(iter(reviews.values()))
        print("\nSchluessel im Pruefbericht:", sorted(sample.keys())[:20])
        entries = sample[_review_key(sample)]
        if entries:
            print("  Felder eines Pruefurteils:", sorted(entries[0].keys()))
            print("  Beispiel:", json.dumps(entries[0], ensure_ascii=False)[:400])


if __name__ == "__main__":
    main()
