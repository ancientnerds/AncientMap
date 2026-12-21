"""D14: which shown sites may be one site? Clusters, with the facts a judge needs.

Four funnels, each an edge between two shown sites; a cluster is a connected set of them:

* `shared_qid`   - the sites carry the same Wikidata item (43 items, 98 sites on 2026-10-08);
* `shared_enwiki` - the sites carry the same English article under different items (12 groups);
* `name_point`   - the same country, within 300 m, trigram similarity of the stored name keys above
                   0.5 (computed in SQL on production, `export.PAIRS_SQL`: 81 pairs);
* `bcases`       - a pair the owner-case classification judged DUP or PART-OF
                   (`output/remediation/bcases/dup_pairs.jsonl`, 181 pairs; a pair whose two sites
                   are not both still shown is counted and left out).

A cluster does not say "duplicate": a shared item is sometimes a class or a container (Abu Simbel,
Aspendos, Kilmartin) and sometimes the wrong item. It carries the distance, the images and links,
the description lane, the items and `created_at` of every member, and the edges that put them
together. The verdict (MERGE, PART_OF, WRONG_ID, DISTINCT) is a later, model-judged stage.

The curated rows already retired as `duplicate_of:<survivor>` that still hold images or links, or
whose name is no name row of their survivor, are written beside the clusters as `retired_loser`
records (22 of 25 hold images, 12 hold links, one - Ciudad Romana de Caparra - only its name): the
merge lane has to move them.

**A run on the site review's findings** (D162): `--review-pairs FILE` builds the clusters from those
pairs alone (edge kind `review`), so the 90 clusters judged in November are not asked again. FILE is
what `site_review/run.py findings --aspect duplicate --status wrong --out FILE` writes, or JSON
lines `{"a": <site id>, "b": <site id>}`; both sites must be shown. It gets a run directory of its
own (`--run-dir`, also of `export.py`, `dup_judge.py` and `mechanical/dup_merge.py waves`); the
retired losers belong to the standing run and are not listed there. D is
`output/remediation/final-2026-12-21/<label>`: what its readers do not agree on is in
`D/dup/OWNER_LIST.jsonl`, which `owner_list_final.py` finds there.

    export.py --run-dir D && dup_clusters.py --run-dir D --review-pairs FILE
    dup_judge.py --run-dir D export --stage dup-verdict --handoff H        (import, dup-recheck, decisions)
    mechanical/dup_merge.py --run-dir D waves --date W

Output `DUP_CLUSTERS.jsonl`: first the clusters (largest first), then the retired losers.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from itertools import combinations
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from identity import common, export  # noqa: E402

OUTPUT = "DUP_CLUSTERS.jsonl"
DUP_PAIRS = common.REPO / "output" / "remediation" / "bcases" / "dup_pairs.jsonl"
#: The classes of `bcases/dup_pairs.jsonl` that make an edge.
BCASES_CLASSES = ("DUP", "PART-OF")
BANDS = ((200, "<=200m"), (2000, "<=2km"), (20000, "<=20km"))
FAR = ">20km"


def band(metres: float) -> str:
    for limit, label in BANDS:
        if metres <= limit:
            return label
    return FAR


class Clusters:
    """Union-find over site ids, remembering the edge that joined them."""

    def __init__(self) -> None:
        self.parent: dict[str, str] = {}
        self.edges: list[dict[str, Any]] = []

    def find(self, site: str) -> str:
        self.parent.setdefault(site, site)
        while self.parent[site] != site:
            self.parent[site] = self.parent[self.parent[site]]
            site = self.parent[site]
        return site

    def join(self, sites: Iterable[str], edge: dict[str, Any]) -> None:
        members = sorted(set(sites))
        self.edges.append({**edge, "sites": members})
        root = self.find(members[0])
        for other in members[1:]:
            self.parent[self.find(other)] = root

    def groups(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = defaultdict(list)
        for site in list(self.parent):
            out[self.find(site)].append(site)
        return {root: sorted(members) for root, members in out.items()}


def shared_qid_edges(qids: Mapping[str, Sequence[str]]) -> dict[str, list[str]]:
    holders: dict[str, list[str]] = defaultdict(list)
    for site, listed in qids.items():
        for qid in listed:
            holders[qid].append(site)
    return {qid: sorted(sites) for qid, sites in sorted(holders.items()) if len(sites) > 1}


def shared_enwiki_edges(
    enwiki: Mapping[str, Sequence[str]], qids: Mapping[str, Sequence[str]]
) -> dict[str, list[str]]:
    """Articles held by more than one site where the holders do not all share one item."""
    holders: dict[str, list[str]] = defaultdict(list)
    for site, titles in enwiki.items():
        for title in titles:
            holders[title.replace("_", " ")].append(site)
    out: dict[str, list[str]] = {}
    for title, sites in sorted(holders.items()):
        items = {tuple(sorted(qids.get(s, ()))) for s in sites}
        if len(items) > 1:
            out[title] = sorted(sites)
    return out


def load_bcases(path: Path = DUP_PAIRS) -> list[dict[str, Any]]:
    return [r for r in common.read_jsonl(path) if r["class"] in BCASES_CLASSES]


def review_pairs(rows: Sequence[Mapping[str, Any]]) -> list[tuple[str, str]]:
    """The pairs of a `--review-pairs` file, each once: `{"a", "b"}`, or a finding of the site review
    whose duplicate entry names the neighbour (`of`)."""
    found: set[tuple[str, str]] = set()
    for number, row in enumerate(rows, start=1):
        if set(row) == {"a", "b"}:
            ends = [(row["a"], row["b"])]
        elif row.get("aspect") == "duplicate":
            ends = [(row["site_id"], part["of"]) for part in row["findings"]]
        else:
            raise common.IdentityError(
                f"review pair {number}: neither a pair nor a duplicate finding"
            )
        for a, b in ends:
            if a == b:
                raise common.IdentityError(f"review pair {number}: {a} is paired with itself")
            found.add((min(a, b), max(a, b)))
    if not found:
        raise common.IdentityError("the review names no pair")
    return sorted(found)


def member(row: Mapping[str, Any], qids: Sequence[str], enwiki: Sequence[str]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "country": row["country"],
        "site_type": row["site_type"],
        "lat": row["lat"],
        "lon": row["lon"],
        "qids": list(qids),
        "enwiki": list(enwiki),
        "created_at": row["created_at"],
        "images": row["images"],
        "links": row["links"],
        "description_chars": row["description_chars"],
        "description_lane": row["description_lane"],
        "names_rows": row["names_rows"],
        "has_card": row["has_card"],
    }


def cluster_id(sites: Sequence[str]) -> str:
    return "dup-" + hashlib.sha256("\n".join(sorted(sites)).encode()).hexdigest()[:10]


#: What a retired loser can still hold: `name` is its own name, while no name row of its survivor
#: carries it (the move makes that row an alias of the survivor).
NAME = "name"


def holds(loser: Mapping[str, Any]) -> list[str]:
    """What the merge lane has to move off a retired loser: its shown images, its content links,
    and its name while that is no name of its survivor. Empty for a loser that is done."""
    held = [kind for kind in ("images", "links") if loser[kind] > 0]
    if not loser["name_is_alias_on_survivor"]:
        held.append(NAME)
    return held


def cluster_records(
    exported: export.Export, clusters: Clusters, counts: dict[str, Any], kinds: Sequence[str]
) -> list[dict[str, Any]]:
    """One record per cluster, largest first, with the facts of its members; the counts of the
    clusters are added to `counts`."""
    shown = common.rows_by_id(exported.shown)
    qids = export.qids_by_site(exported.ext_ids)
    enwiki = export.enwiki_by_site(exported.ext_ids)
    records: list[dict[str, Any]] = []
    for sites in clusters.groups().values():
        rows = sorted((shown[s] for s in sites), key=lambda r: (r["created_at"], r["id"]))
        distances = [common.metres(a, b) for a, b in combinations(rows, 2)]
        members = [member(r, qids.get(r["id"], []), enwiki.get(r["id"], [])) for r in rows]
        edges = [e for e in clusters.edges if e["sites"][0] in set(sites)]
        records.append(
            {
                "record": "cluster",
                "cluster_id": cluster_id(sites),
                "size": len(rows),
                "kinds": sorted({e["kind"] for e in edges}),
                "bcases_classes": sorted({e["class"] for e in edges if e["kind"] == "bcases"}),
                "max_distance_m": round(max(distances), 1),
                "min_distance_m": round(min(distances), 1),
                "distance_band": band(max(distances)),
                "edges": edges,
                "members": members,
            }
        )
    records.sort(key=lambda r: (-r["size"], r["cluster_id"]))
    counts["clusters"] = len(records)
    counts["cluster_sites"] = sum(r["size"] for r in records)
    counts["largest_cluster"] = max((r["size"] for r in records), default=0)
    counts["bands"] = {
        label: sum(1 for r in records if r["distance_band"] == label)
        for label in [b[1] for b in BANDS] + [FAR]
    }
    counts["kinds"] = {kind: sum(1 for r in records if kind in r["kinds"]) for kind in kinds}
    return records


def build_review(
    exported: export.Export, pairs: Sequence[tuple[str, str]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The clusters of the site review's pairs alone, in the shape `build` gives."""
    shown = common.rows_by_id(exported.shown)
    hidden = sorted({s for pair in pairs for s in pair} - set(shown))
    if hidden:
        raise common.IdentityError(
            f"{len(hidden)} site(s) of the review's pairs are not shown curated sites: {hidden[:3]}"
        )
    clusters = Clusters()
    for a, b in pairs:
        metres = round(common.metres(shown[a], shown[b]), 1)
        clusters.join((a, b), {"kind": "review", "metres": metres})
    counts: dict[str, Any] = {"review_pairs": len(clusters.edges)}
    return cluster_records(exported, clusters, counts, ("review",)), counts


def build(
    exported: export.Export, bcases: Sequence[Mapping[str, Any]]
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    shown = common.rows_by_id(exported.shown)
    qids = export.qids_by_site(exported.ext_ids)
    enwiki = export.enwiki_by_site(exported.ext_ids)
    clusters = Clusters()
    counts: dict[str, Any] = {}

    for qid, sites in shared_qid_edges(qids).items():
        clusters.join(sites, {"kind": "shared_qid", "qid": qid})
    counts["shared_qid_items"] = len(clusters.edges)
    counts["shared_qid_sites"] = len({s for e in clusters.edges for s in e["sites"]})

    before = len(clusters.edges)
    for title, sites in shared_enwiki_edges(enwiki, qids).items():
        clusters.join(sites, {"kind": "shared_enwiki", "title": title})
    counts["shared_enwiki_groups"] = len(clusters.edges) - before

    before = len(clusters.edges)
    for pair in exported.pairs:
        clusters.join(
            (pair["a"], pair["b"]),
            {
                "kind": "name_point",
                "metres": pair["metres"],
                "similarity": pair["similarity"],
            },
        )
    counts["name_point_pairs"] = len(clusters.edges) - before

    before = len(clusters.edges)
    left_out = 0
    for pair in bcases:
        if pair["a"] not in shown or pair["b"] not in shown:
            left_out += 1
            continue
        clusters.join(
            (pair["a"], pair["b"]),
            {"kind": "bcases", "class": pair["class"], "metres": pair["distance_m"]},
        )
    counts["bcases_pairs"] = len(clusters.edges) - before
    counts["bcases_pairs_left_out_not_shown"] = left_out
    records = cluster_records(
        exported, clusters, counts, ("shared_qid", "shared_enwiki", "name_point", "bcases")
    )

    losers = [
        {"record": "retired_loser", **loser, "holds": holds(loser)}
        for loser in exported.losers
        if holds(loser)
    ]
    counts["retired_losers"] = len(exported.losers)
    counts["retired_losers_holding"] = len(losers)
    counts["retired_losers_holding_images"] = sum(1 for r in losers if r["images"] > 0)
    counts["retired_losers_holding_links"] = sum(1 for r in losers if r["links"] > 0)
    counts["retired_losers_holding_name"] = sum(1 for r in losers if NAME in r["holds"])
    counts["retired_losers_survivor_not_shown"] = sum(
        1 for r in exported.losers if r["survivor_scope_status"] == "retired"
    )
    return records + losers, counts


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="D14 duplicate clusters.")
    parser.add_argument("--root", type=Path, default=None, help="main checkout (default: found)")
    parser.add_argument("--run-dir", type=Path, default=None, help="the discovery's directory")
    parser.add_argument(
        "--review-pairs", type=Path, default=None, help="cluster the site review's pairs alone"
    )
    args = parser.parse_args(argv)
    if args.review_pairs is not None and args.run_dir is None:
        parser.error(
            "--review-pairs needs --run-dir: a run on the site review's findings never replaces the "
            "standing discovery"
        )
    run = args.run_dir or common.run_dir(args.root)
    exported = export.load_export(run / common.EXPORT_FILE)
    if args.review_pairs is None:
        records, counts = build(exported, load_bcases())
    else:
        records, counts = build_review(exported, review_pairs(common.read_jsonl(args.review_pairs)))
    common.write_jsonl(run / OUTPUT, records)
    common.record_counts(run, "dup_clusters", counts)
    print(counts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
