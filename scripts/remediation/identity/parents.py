"""D25: which shown sites are components of another shown site (`parent_site_id`)?

A candidate pair is two shown sites of one country within 2 km where the significant words of one
name are a strict subset of the other's ("Abu Simbel" and "Abu Simbel Small Temple"): the shorter
name is the parent, the longer the child. The second source is Wikidata (campaign of 2026-12-21): a
shown site whose item names another shown site's item as part of (P361), location (P276) or on the
terrain of (P706), in the same country and at most `WIKIDATA_MAX_METRES` away - read from the local
harvest, nothing is fetched. The page already renders a "part of" link for a parent
(`api/routes/sites_html.py`).

This is a candidate list, not a verdict. A pair can be a duplicate (it also shares an item), a
different place with a similar name, or a chain (the parent is itself a child). The record carries
what the later question needs: both items, the distance, and the flags `shared_qid` (one item
for both: a D14 cluster as well), `parent_is_child` (depth above one), `competing_parents`
(the child has more than one candidate parent, the best supported first: `rank`), `sources` (what
makes it a candidate: `name-contained`, `wikidata-P361`, ...). The write lane's own invariants (same country,
at most 5 km, parent shown and not a duplicate loser, depth one) are tested there.

Output `PARENT_CANDIDATES.jsonl`: one line per parent, the one with most children first.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from fields import harvest as H  # noqa: E402

from identity import common, entities, export  # noqa: E402

OUTPUT = "PARENT_CANDIDATES.jsonl"
MAX_METRES = 2000.0
#: One degree of latitude in metres: the sweep stops when the latitudes are further apart.
METRES_PER_DEGREE = 111_320.0
LIMITS = (200, 500, 1000, 2000)
#: The write lane refuses a parent further away than this (`mechanical/parent.py`).
WIKIDATA_MAX_METRES = 5000.0
#: The statements that say one thing lies in another, the strongest first.
CONTAINERS = ("P361", "P276", "P706")
NAME_SOURCE = "name-contained"
#: A `PART_OF` the duplicate question decided (`parent_judge.merge_questions` adds it).
DUP_SOURCE = "dup-part-of"
#: The sources of a candidate, best first: what orders the competing parents of one child.
SOURCES = (DUP_SOURCE, *(f"wikidata-{p}" for p in CONTAINERS), NAME_SOURCE)


def candidate_pairs(
    rows: Sequence[Mapping[str, Any]],
) -> list[tuple[float, Mapping[str, Any], Mapping[str, Any]]]:
    """`(metres, parent, child)` for every pair within `MAX_METRES`, same country, whose parent's
    significant words are a strict subset of the child's."""
    words = {r["id"]: common.tokens(r["name"]) for r in rows}
    ordered = sorted(rows, key=lambda r: (r["lat"], r["id"]))
    reach = MAX_METRES / METRES_PER_DEGREE
    pairs: list[tuple[float, Mapping[str, Any], Mapping[str, Any]]] = []
    for i, a in enumerate(ordered):
        for b in ordered[i + 1 :]:
            if b["lat"] - a["lat"] > reach:
                break
            if a["country"] != b["country"]:
                continue
            left, right = words[a["id"]], words[b["id"]]
            if not left or not right or not (left < right or right < left):
                continue
            metres = common.metres(a, b)
            if metres > MAX_METRES:
                continue
            pairs.append((metres, a, b) if left < right else (metres, b, a))
    return sorted(pairs, key=lambda p: (p[0], p[1]["id"], p[2]["id"]))


def wikidata_pairs(
    rows: Sequence[Mapping[str, Any]],
    qids: Mapping[str, Sequence[str]],
    store: entities.EntityStore,
) -> tuple[list[tuple[float, Mapping[str, Any], Mapping[str, Any], str]], int]:
    """`(metres, parent, child, source)` for every shown site whose item names another shown site's
    item through one of `CONTAINERS`, same country, at most `WIKIDATA_MAX_METRES` apart; and how many
    items the harvest does not hold (counted, never read as "names no parent"). An item two shown
    sites carry names no one of them: it is left to the duplicates (D14)."""
    held: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        for qid in qids.get(row["id"], ()):
            held[qid].append(row)
    pairs: list[tuple[float, Mapping[str, Any], Mapping[str, Any], str]] = []
    missing = 0
    for child in rows:
        for qid in qids.get(child["id"], ()):
            entity, _ = store.get(qid)
            if entity is None:
                missing += 1
                continue
            for prop in CONTAINERS:
                for named in H.item_ids(entity, prop):
                    carriers = held.get(named, [])
                    if len(carriers) != 1 or carriers[0]["id"] == child["id"]:
                        continue
                    parent = carriers[0]
                    metres = common.metres(parent, child)
                    if parent["country"] == child["country"] and metres <= WIKIDATA_MAX_METRES:
                        pairs.append((metres, parent, child, f"wikidata-{prop}"))
    return sorted(pairs, key=lambda p: (p[0], p[1]["id"], p[2]["id"], p[3])), missing


def rank(sources: Sequence[str], metres: float) -> tuple[int, float]:
    """The order of a child's competing parents: the strongest source first, then the nearest."""
    return min(SOURCES.index(s) for s in sources), metres


def brief(row: Mapping[str, Any], qids: Sequence[str]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "country": row["country"],
        "site_type": row["site_type"],
        "lat": row["lat"],
        "lon": row["lon"],
        "qids": list(qids),
        "images": row["images"],
        "links": row["links"],
        "description_lane": row["description_lane"],
        "parent_site_id": row["parent_site_id"],
    }


def build(
    exported: export.Export, store: entities.EntityStore
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    qids = export.qids_by_site(exported.ext_ids)
    named = candidate_pairs(exported.shown)
    linked, missing = wikidata_pairs(exported.shown, qids, store)
    sources: dict[tuple[str, str], list[str]] = defaultdict(list)
    found: dict[tuple[str, str], tuple[float, Mapping[str, Any], Mapping[str, Any]]] = {}
    for metres, parent, child, source in [*((*p, NAME_SOURCE) for p in named), *linked]:
        key = (parent["id"], child["id"])
        if source not in sources[key]:
            sources[key].append(source)
        found[key] = (metres, parent, child)
    pairs = sorted(found.values(), key=lambda p: (p[0], p[1]["id"], p[2]["id"]))
    children_of: dict[str, list[tuple[float, Mapping[str, Any]]]] = defaultdict(list)
    parents_of: dict[str, dict[str, tuple[int, float]]] = defaultdict(dict)
    parent_rows: dict[str, Mapping[str, Any]] = {}
    for metres, parent, child in pairs:
        children_of[parent["id"]].append((metres, child))
        parents_of[child["id"]][parent["id"]] = rank(sources[parent["id"], child["id"]], metres)
        parent_rows[parent["id"]] = parent

    records: list[dict[str, Any]] = []
    for parent_id, kids in children_of.items():
        parent = parent_rows[parent_id]
        listed = []
        for metres, child in sorted(kids, key=lambda k: (k[0], k[1]["id"])):
            listed.append(
                {
                    **brief(child, qids.get(child["id"], [])),
                    "metres": round(metres, 1),
                    "shared_qid": bool(
                        set(qids.get(child["id"], [])) & set(qids.get(parent_id, []))
                    ),
                    "sources": sorted(sources[parent_id, child["id"]], key=SOURCES.index),
                    "competing_parents": [
                        p
                        for p in sorted(
                            parents_of[child["id"]], key=lambda p: (parents_of[child["id"]][p], p)
                        )
                        if p != parent_id
                    ],
                }
            )
        records.append(
            {
                "parent": brief(parent, qids.get(parent_id, [])),
                "parent_is_child": parent_id in parents_of,
                "n_children": len(listed),
                "max_metres": listed[-1]["metres"],
                "children": listed,
            }
        )
    records.sort(
        key=lambda r: (-r["n_children"], r["parent"]["name"].casefold(), r["parent"]["id"])
    )

    counts: dict[str, Any] = {
        "shown": len(exported.shown),
        "pairs": len(pairs),
        "pairs_by_name": len(named),
        "pairs_by_wikidata": len({(p[1]["id"], p[2]["id"]) for p in linked}),
        "pairs_by_wikidata_only": sum(1 for s in sources.values() if NAME_SOURCE not in s),
        "items_not_harvested": missing,
        "parents": len(records),
        "children": len(parents_of),
        "shared_qid_pairs": sum(1 for r in records for c in r["children"] if c["shared_qid"]),
        "parents_that_are_children": sum(1 for r in records if r["parent_is_child"]),
        "children_with_competing_parents": sum(1 for p in parents_of.values() if len(p) > 1),
        "parent_site_id_already_set": sum(1 for r in exported.shown if r["parent_site_id"]),
    }
    for limit in LIMITS:
        within = [p for p in pairs if p[0] <= limit]
        counts[f"pairs_within_{limit}m"] = len(within)
        counts[f"parents_within_{limit}m"] = len({p[1]["id"] for p in within})
    counts["largest_family"] = max((r["n_children"] for r in records), default=0)
    counts["countries"] = len(Counter(r["parent"]["country"] for r in records))
    return records, counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D25 parent candidates.")
    parser.add_argument("--root", type=Path, default=None, help="main checkout (default: found)")
    args = parser.parse_args(argv)
    run = common.run_dir(args.root)
    exported = export.load_export(run / common.EXPORT_FILE)
    records, counts = build(exported, entities.default_store(args.root))
    common.write_jsonl(run / OUTPUT, records)
    common.record_counts(run, "parents", counts)
    print(counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
