"""The site review, command by command (what it is for: `site_review/__init__.py`).

    run.py snapshot --run DIR
        one read-only production read of every visible curated site: DIR/SNAPSHOT-<n>.jsonl and
        SNAPSHOT-<n>.json (read_at, count, sha256); a read no round was asked from is replaced
    run.py export --run DIR --handoff H [--batch-size 12] [--sites FILE] [--batches N]
                  [--wiki-cache DIR] [--harvest DIR] [--runs DIR] [--store DIR]
        one question per site into the Opus handoff H, the sites without a web- or article-proven
        text first (lane L, N, none), then W and S; a handoff is one review round. It asks from the
        latest read, and a site only once from the same read: before a site is asked again, and
        before a site inserted since can be asked, run `snapshot`
    run.py pictures --run DIR
        the contact sheets of the exported batches, 6 pictures each
    run.py brief --run DIR --handoff H --batch-id B
        the complete prompt for the one agent of a batch
    run.py record --run DIR --handoff H --batch-id B --answered-by AGENT --model claude-opus-5-6
                  --file ANSWERS.json
        every answer of the batch through the machine checks; all recorded, or none and every
        problem named (exit 1)
    run.py import --run DIR --handoff H
        the answered batches into DIR/REVIEW.jsonl, one row per site and round
    run.py findings --run DIR [--aspect A] [--status S] [--why W] [--out FILE] [--ids FILE]
        the findings of each site's latest round: rows to --out, site ids to --ids
    run.py prune --run DIR
        the sheets, packets and article copies of imported batches

Every command prints one JSON line with counts (`brief` prints the prompt). A run directory:

    SNAPSHOT-<n>.jsonl, .json      the reads
    ROUNDS.jsonl                   one line per handoff: number, read, sources, sha256 of the rules
    ORDER-<round>.jsonl            one line per asked site in the order asked, with what the checks need
    RULES-<round>.txt              the question's text ahead of every packet of the round
    packets/<batch>/PART-<n>.txt   the batch's packets, to read
    articles/<site>-<n>.txt        an article the packet cuts
    sheets/<batch>-<n>.jpg         the pictures
    REVIEW.jsonl                   the answers

The exact question of a site is its prompt file in the handoff: the round's rules, `PACKET_MARK`, the
packet. The files under packets/ repeat the packets so that an agent reads the rules once.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402
from gallery_audit.vision import Images  # noqa: E402
from identity import common  # noqa: E402
from identity.export import QUIET, READ_ONLY_SET, SHOWN  # noqa: E402
from identity.wiki import CACHE_SUBDIR, WikiIndex  # noqa: E402
from mechanical.plan import (  # noqa: E402
    parse_tagged_export,
    tagged_export_script,
    write_tagged_export,
)
from run_files import now, write_json  # noqa: E402
from vlm_pilot import common as pilot  # noqa: E402

from pipeline.normalizers.dates import label_borderline  # noqa: E402
from pipeline.utils.text import categorize_period  # noqa: E402
from site_review import packet as P  # noqa: E402
from site_review import questions as QU  # noqa: E402

ROUNDS, REVIEW = "ROUNDS.jsonl", "REVIEW.jsonl"
#: Where a shown picture lies on disk: the image tree, its case twins, and the shards the import
#: waves of 2026-10 wrote beside the tree (`docs/procedures/WD2_SERVED_IMAGE_AND_SCOPE.md`).
STORES = (pilot.OFFSITE_IMAGES, pilot.OFFSITE_CASE_COLLISIONS, pilot.OFFSITE_ROOT)
PACKETS, ARTICLES, SHEETS = "packets", "articles", "sheets"
PACKET_MARK = "\n\n===== THE PACKET =====\n\n"
#: A part stays below what one file read of an agent returns (25,000 tokens).
PART_CHARS = 60_000
BATCH_SIZE = 12
CELLS, COLUMNS, CELL_SIZE = 6, 3, (520, 390)
WC_RUNS_SUBDIR = Path("output") / "remediation" / "wc_runner" / "runs"
#: The harvest of 2026-11-05, the fullest on disk (every current item, and `ITEM_LABELS.json`).
HARVEST_SUBDIR = Path("output") / "remediation" / "fields" / "wd5x" / "harvest"


class ReviewError(ValueError):
    """The run directory or the request is not one this command can work on."""


# ------------------------------------------------------------------------------------ the read
SITES_SQL = f"""
SELECT u.id::text AS site_id, u.name, u.country, u.site_type, u.period_start, u.period_end,
       u.period_name, u.lat, u.lon, u.source_url, u.description, u.scope_status,
       u.parent_site_id::text AS parent_site_id, u.thumbnail_url,
       u.raw_data -> 'description_citations' AS citations,
       u.raw_data -> '_description_provenance' AS description_provenance,
       u.raw_data -> '_description_check' AS description_check,
       u.raw_data -> '_card_provenance' AS card_provenance,
       c.card_description AS card,
       coalesce((SELECT json_agg(n.name ORDER BY n.name) FROM unified_site_names n
                  WHERE n.site_id = u.id), '[]'::json) AS aliases,
       coalesce((SELECT json_agg(e.value ORDER BY e.value) FROM site_external_ids e
                  WHERE e.site_id = u.id AND e.kind = 'wikidata_qid'), '[]'::json) AS qids,
       coalesce((SELECT json_agg(e.value ORDER BY e.value) FROM site_external_ids e
                  WHERE e.site_id = u.id AND e.kind = 'enwiki_title'), '[]'::json) AS enwiki,
       row_to_json(p) AS picture
  FROM unified_sites u
  LEFT JOIN card_stats c ON c.site_id = u.id
  LEFT JOIN LATERAL (
       SELECT w.id, w.filename, w.title, w.author, w.license, w.commons_page_url, w.width,
              w.height, w.is_hero, w.source_type, w.file_size_bytes
         FROM wiki_images w
        WHERE w.site_id = u.id AND w.is_excluded IS NOT TRUE
        ORDER BY w.is_hero DESC, w.is_lead DESC, w.sort_order, w.id
        LIMIT 1) p ON true
 WHERE {SHOWN}
 ORDER BY u.id"""
#: The box is a rough cut by the point index (2 km are 0.06 degrees of longitude at 73 N); the
#: distance decides.
NEAR_SQL = f"""
SELECT u.id::text AS site_id, v.id::text AS id, v.name, v.site_type,
       round(ST_Distance(u.geom::geography, v.geom::geography)::numeric)::int AS metres
  FROM unified_sites u
  JOIN unified_sites v ON v.source_id = 'ancient_nerds' AND v.id <> u.id
   AND v.scope_status IS DISTINCT FROM 'retired'
   AND v.geom && ST_Expand(u.geom, 0.1)
   AND ST_DWithin(u.geom::geography, v.geom::geography, 2000)
 WHERE {SHOWN}
 ORDER BY u.id, metres, v.id"""
FIELDS_SQL = f"""
SELECT DISTINCT ON (l.row_pk, l.column_name)
       l.row_pk AS site_id, l.column_name, l.run_stamp, l.new_value, l.evidence
  FROM remediation_change_log l
 WHERE l.table_name = 'unified_sites'
   AND l.column_name IN ({", ".join(f"'{name}'" for name in P.EVIDENCE_FIELDS)})
   AND l.row_pk IN (SELECT u.id::text FROM unified_sites u WHERE {SHOWN})
 ORDER BY l.row_pk, l.column_name, l.id DESC"""
PARTS = (("site", SITES_SQL), ("near", NEAR_SQL), ("field", FIELDS_SQL))


def snapshot_script() -> str:
    """The one read of a snapshot: the tagged export's read-only transaction, in a session whose
    default is read-only too (as `identity/export.py` sends it)."""
    script = tagged_export_script(PARTS)
    return QUIET + READ_ONLY_SET + script.removeprefix(QUIET)


def _holds(live: Any, journalled: str | None) -> bool:
    """Whether the last journalled value is the live one (a number as a number)."""
    if live is None or journalled is None:
        return False
    if isinstance(live, str):
        return live == journalled
    return float(live) == float(journalled)


def field_evidence(live: Any, row: Mapping[str, Any]) -> dict[str, Any] | None:
    """The page quotes behind a field's last journalled write, while that value still stands: only
    entries that name a web page (the owner's decisions and code files are no source for a site),
    and `rule` when the write says that no source dates the place."""
    if not _holds(live, row["new_value"]):
        return None
    entries = [e for e in row["evidence"] or [] if isinstance(e, dict)]
    quotes = [
        {"url": e["url"], "quote": e["quote"]}
        for e in entries
        if str(e.get("url") or "").startswith("http") and str(e.get("quote") or "").strip()
    ]
    rule = any(e.get("status") == "RULE" for e in entries)
    return {"run": row["run_stamp"], "quotes": quotes, "rule": rule} if quotes or rule else None


def _shown_picture(row: Mapping[str, Any]) -> dict[str, Any] | None:
    """The picture the page and the export show (`static_exporter.site_index_rows`,
    `sites_html._related_content`): the first row of the gallery that is not excluded, else the
    record's own `thumbnail_url`."""
    if row["picture"] is not None:
        return {**row["picture"], "url": None}
    if row["thumbnail_url"]:
        return {"id": None, "filename": None, "url": row["thumbnail_url"]}
    return None


def snapshot_rows(rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The snapshot's lines: a site with its band, shown picture, neighbours and field evidence."""
    sites = {row["site_id"]: row for row in rows["site"]}
    if not sites:
        raise ReviewError("the read holds no visible site: production did not answer")
    near: dict[str, list[dict[str, Any]]] = {sid: [] for sid in sites}
    for row in rows["near"]:
        near[row["site_id"]].append({k: row[k] for k in ("id", "name", "site_type", "metres")})
    fields: dict[str, dict[str, Any]] = {sid: {} for sid in sites}
    for row in rows["field"]:
        found = field_evidence(sites[row["site_id"]][row["column_name"]], row)
        if found is not None:
            fields[row["site_id"]][row["column_name"]] = found
    twins = P.same_item(rows["site"])
    out = []
    for sid, row in sites.items():
        listed = {n["id"]: n for n in near[sid]}
        for other in twins.get(sid, []):
            site = sites[other]
            listed.setdefault(
                other,
                {
                    "id": other,
                    "name": site["name"],
                    "site_type": site["site_type"],
                    "metres": round(common.metres(row, site)),
                },
            )["same_item"] = True
        # a site with the same item comes first: the list a packet prints is cut at the far end
        neighbours = sorted(
            listed.values(), key=lambda n: (not n.get("same_item"), n["metres"], n["id"])
        )
        out.append(
            {
                **row,
                "band": categorize_period(row["period_start"]),
                "picture": _shown_picture(row),
                "neighbours": neighbours,
                "field_evidence": fields[sid],
            }
        )
    return out


def snapshot_name(number: int) -> str:
    return f"SNAPSHOT-{number}.jsonl"


def last_read(run: Path) -> int:
    """The number of the latest finished read (its `.json` is written last), 0 without one."""
    return max((int(path.stem.split("-")[1]) for path in run.glob("SNAPSHOT-*.json")), default=0)


def snapshot(run: Path) -> dict[str, Any]:
    """A new read of production. A run keeps every read a round was asked from; one that no round
    used is replaced."""
    number = max(last_read(run), 1)
    if any(entry["snapshot"] == snapshot_name(number) for entry in rounds(run)):
        number += 1
    path = run / snapshot_name(number)
    raw = run / "EXPORT.jsonl"
    write_tagged_export(snapshot_script(), raw)
    rows, read_at = parse_tagged_export(
        raw.read_text(encoding="utf-8"), [kind for kind, _ in PARTS]
    )
    sites = snapshot_rows(rows)
    common.write_jsonl(path, sites)
    raw.unlink()
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = {"snapshot": path.name, "read_at": read_at, "count": len(sites), "sha256": digest}
    write_json(path.with_suffix(".json"), meta)
    return meta


def read_snapshot(run: Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """The latest read, and what its `.json` says of it."""
    number = last_read(run)
    if not number:
        raise ReviewError(f"{run} holds no finished snapshot")
    path = run / snapshot_name(number)
    meta = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    if hashlib.sha256(path.read_bytes()).hexdigest() != meta["sha256"]:
        raise ReviewError(f"{path} is not the read its .json names: run `snapshot` again")
    return common.read_jsonl(path), meta


# ------------------------------------------------------------------------------------ the export
def order(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """Lane L, N and no text first, then W and S (O31), each by id."""
    return sorted(rows, key=lambda row: (not P.first_group(row), row["site_id"]))


def read_ids(path: Path) -> list[str]:
    """One site id per line."""
    return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def rounds(run: Path) -> list[dict[str, Any]]:
    path = run / ROUNDS
    return common.read_jsonl(path) if path.exists() else []


def round_of(run: Path, handoff: Path) -> dict[str, Any]:
    for entry in rounds(run):
        if entry["handoff"] == handoff.resolve().as_posix():
            return entry
    raise ReviewError(f"{handoff} is no round of {run}: export it first")


def order_rows(run: Path, number: int) -> list[dict[str, Any]]:
    return common.read_jsonl(run / f"ORDER-{number}.jsonl")


def batch_rows(run: Path, number: int, batch_id: str) -> list[dict[str, Any]]:
    rows = [row for row in order_rows(run, number) if row["batch_id"] == batch_id]
    if not rows:
        raise ReviewError(f"round {number} has no batch {batch_id}")
    return rows


def _local_picture(row: Mapping[str, Any], store: Images) -> str | None:
    """The shown picture's file in the offsite copy, or `None` for one that is not local. A file of
    another size than its row is an older one of that name and is passed over."""
    picture = row["picture"]
    if picture is None or picture["filename"] is None:
        return None
    for root, tree in store.trees:
        hit = pilot.resolve(tree, row["site_id"], picture["filename"])
        if hit is not None and picture["file_size_bytes"] in (None, hit[1]):
            return (root / pilot.shard_for(row["site_id"]) / hit[0]).as_posix()
    return None  # named "not local" in the packet, counted, and never fetched


def parts_of(packets: Sequence[str], limit: int = PART_CHARS) -> list[str]:
    """The packets joined into files of at most `limit` characters, no packet split."""
    out: list[str] = []
    for text in packets:
        if out and len(out[-1]) + len(text) < limit:
            out[-1] += "\n" + text
        else:
            out.append(text)
    return out


def _write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def export(
    run: Path,
    handoff: Path,
    *,
    wiki: WikiIndex,
    harvest: P.Harvest,
    evidence: P.Evidence,
    store: Images,
    batch_size: int = BATCH_SIZE,
    sites: Sequence[str] | None = None,
    batches: int | None = None,
) -> dict[str, Any]:
    snapshot_all, meta = read_snapshot(run)
    known = rounds(run)
    if any(entry["handoff"] == handoff.resolve().as_posix() for entry in known):
        raise ReviewError(f"{handoff} is a round of {run} already: a round is exported once")
    number = len(known) + 1
    rows = order(snapshot_all)
    if sites is not None:
        unknown = sorted(set(sites) - {row["site_id"] for row in rows})
        if unknown:
            raise ReviewError(
                f"{len(unknown)} id(s) are no visible site of the snapshot: {unknown[:5]}"
            )
        rows = [row for row in rows if row["site_id"] in set(sites)]
    if batches is not None:
        rows = rows[: batches * batch_size]
    asked_before = {
        row["site_id"]
        for entry in known
        if entry["snapshot"] == meta["snapshot"]
        for row in order_rows(run, entry["round"])
    }
    again = [row["site_id"] for row in rows if row["site_id"] in asked_before]
    if again:
        raise ReviewError(
            f"{len(again)} site(s) were asked from {meta['snapshot']} already: run `snapshot` first, "
            f"a new round judges what the page shows now: {again[:5]}"
        )
    types = QU.proposable_types([row["site_type"] for row in snapshot_all if row["site_type"]])
    rules = QU.rules(types)
    counts: Counter[str] = Counter()
    sizes: list[int] = []
    asked: list[dict[str, Any]] = []
    for start in range(0, len(rows), batch_size):
        batch_id = f"r{number}-b{start // batch_size + 1:04d}"
        packets = []
        articles = run / ARTICLES / batch_id  # its own: a later round may cut a newer text
        for place, row in enumerate(rows[start : start + batch_size], start=1):
            local = _local_picture(row, store)
            sheet = f"{SHEETS}/{batch_id}-{(place - 1) // CELLS + 1}.jpg" if local else None
            made = P.render(
                row,
                number=place,
                cell=f"cell {place} of {Path(sheet).name}" if sheet else None,
                evidence=evidence,
                harvest=harvest,
                wiki=wiki,
                article_dir=articles.as_posix(),
            )
            for name, text in made.articles:
                _write_text(articles / name, text)
            OH.export(
                handoff,
                batch_id=batch_id,
                stage=QU.STAGE,
                label=row["site_id"],
                field=None,
                prompt=rules + PACKET_MARK + made.text,
            )
            packets.append(made.text)
            sizes.append(len(made.text))
            counts["pictures"] += local is not None
            counts["not_local"] += row["picture"] is not None and local is None
            counts["articles"] += len(made.articles)
            asked.append(
                {
                    "site_id": row["site_id"],
                    "name": row["name"],
                    "batch_id": batch_id,
                    "place": place,
                    "lane": P.lane_of(row),
                    "site_type": row["site_type"],
                    "country": row["country"],
                    "band": row["band"],
                    "description_sha256": P.sha(row["description"]) if row["description"] else None,
                    "sentences": list(made.sentences),
                    "card": row["card"],
                    "empty": sorted(P.empty_fields(row)),
                    "neighbours": [n["id"] for n in row["neighbours"][: P.MAX_NEIGHBOURS]],
                    "borderline": label_borderline(row),
                    "articles": [name for name, _ in made.articles],
                    "sheet": sheet,
                    "picture_file": local,
                    "picture_id": None if row["picture"] is None else row["picture"]["id"],
                    "packet_chars": len(made.text),
                }
            )
        for part, text in enumerate(parts_of(packets), start=1):
            _write_text(run / PACKETS / batch_id / f"PART-{part}.txt", text)
    common.write_jsonl(run / f"ORDER-{number}.jsonl", asked)
    _write_text(run / f"RULES-{number}.txt", rules)
    entry = {
        "round": number,
        "handoff": handoff.resolve().as_posix(),
        "prompt_id": QU.PROMPT_ID,
        "rules_sha256": P.sha(rules),
        "types": types,
        "read_at": meta["read_at"],
        "snapshot": meta["snapshot"],
        "snapshot_sha256": meta["sha256"],
        "exported_at": now(),
        "wiki_cache": wiki.root.as_posix(),
        "harvest": harvest.root.as_posix(),
        "batch_size": batch_size,
        "sites": len(asked),
    }
    common.write_jsonl(run / ROUNDS, [*known, entry])
    return {
        "round": number,
        "sites": len(asked),
        "batches": len({row["batch_id"] for row in asked}),
        "rules_chars": len(rules),
        "packet_chars": sum(sizes),
        "largest_packet": max(sizes, default=0),
        **dict(counts),
    }


# ------------------------------------------------------------------------------------ the sheets
def draw_sheet(cells: Mapping[int, Path], path: Path) -> None:
    """One sheet: each picture whole in its cell, the site's number in the cell's corner. `cells`
    maps a cell (0 to 5) to `(number, file)`."""
    from PIL import Image, ImageDraw, ImageFont

    width, height = CELL_SIZE
    sheet = Image.new("RGB", (width * COLUMNS, height * (CELLS // COLUMNS)), (40, 40, 44))
    pen = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=34)
    for place, source in sorted(cells.items()):
        cell = (place - 1) % CELLS
        left, top = cell % COLUMNS * width, cell // COLUMNS * height
        with Image.open(source) as picture:
            shown = picture.convert("RGB")
        shown.thumbnail((width - 6, height - 6))
        sheet.paste(shown, (left + (width - shown.width) // 2, top + (height - shown.height) // 2))
        pen.rectangle((left + 3, top + 3, left + 57, top + 47), fill=(255, 220, 0))
        pen.text((left + 30, top + 25), str(place), fill=(0, 0, 0), font=font, anchor="mm")
    path.parent.mkdir(parents=True, exist_ok=True)
    # whole or not at all: `pictures` keeps a sheet that is there
    unfinished = path.with_suffix(".tmp")
    sheet.save(unfinished, format="JPEG", quality=82)
    unfinished.replace(path)


def reviewed(run: Path) -> list[dict[str, Any]]:
    path = run / REVIEW
    return common.read_jsonl(path) if path.exists() else []


def imported(run: Path) -> set[tuple[int, str]]:
    return {(row["round"], row["batch_id"]) for row in reviewed(run)}


def pictures(run: Path) -> dict[str, Any]:
    """The sheets of every exported batch that is not imported yet; a sheet on disk is kept."""
    done = imported(run)
    sheets: dict[str, dict[int, Path]] = {}
    for entry in rounds(run):
        for row in order_rows(run, entry["round"]):
            if row["sheet"] and (entry["round"], row["batch_id"]) not in done:
                sheets.setdefault(row["sheet"], {})[row["place"]] = Path(row["picture_file"])
    made = 0
    for name, cells in sheets.items():
        if not (run / name).exists():
            draw_sheet(cells, run / name)
            made += 1
    size = sum((run / name).stat().st_size for name in sheets)
    return {"sheets": len(sheets), "drawn": made, "bytes": size}


# ------------------------------------------------------------------------------------ the brief
_BRIEF = """
YOUR BATCH: {batch_id}, {sites} sites. Read these files completely, one after the other:
{parts}
{sheets}
Search a full article (named in a packet that cuts it) with grep before you say not_in_source.
Write your JSON list to {answers}
then record it, with the model id your own system prompt names:
  {record}
If it answers with problems, nothing is recorded: correct the file and run it again. You are done \
when it prints "recorded". Your last message is that line and nothing else.
"""


def _command(*words: str) -> str:
    return " ".join([Path(sys.executable).as_posix(), "-X", "utf8", _HERE.as_posix(), *words])


def brief(run: Path, handoff: Path, batch_id: str) -> str:
    """The complete prompt of a batch's agent: the round's rules, the files to read, the recording."""
    run = run.resolve()
    entry = round_of(run, handoff)
    rows = batch_rows(run, entry["round"], batch_id)
    folder = run / PACKETS / batch_id
    parts = sorted(folder.glob("PART-*.txt"), key=lambda p: int(p.stem.split("-")[1]))
    if not parts:
        raise ReviewError(f"{folder} holds no packets: the batch is pruned")
    sheets = sorted({row["sheet"] for row in rows if row["sheet"]})
    absent = [name for name in sheets if not (run / name).exists()]
    if absent:
        raise ReviewError(f"{absent} not drawn yet: run `pictures` first")
    answers = run / "answers" / f"{batch_id}.json"
    answers.parent.mkdir(exist_ok=True)
    record = _command(
        "record", "--run", run.as_posix(), "--handoff", handoff.resolve().as_posix(),
        "--batch-id", batch_id, "--answered-by", f"review-{batch_id}",
        "--model", RO.role(QU.ROLE).model, "--file", answers.as_posix(),
    )  # fmt: skip
    return (run / f"RULES-{entry['round']}.txt").read_text(encoding="utf-8") + _BRIEF.format(
        batch_id=batch_id,
        sites=len(rows),
        parts="\n".join(f"  {path.as_posix()}" for path in parts),
        sheets="Then look at the pictures:\n"
        + "\n".join(f"  {(run / name).as_posix()}" for name in sheets)
        if sheets
        else "No picture of this batch is on disk.",
        answers=answers.as_posix(),
        record=record,
    )


# ------------------------------------------------------------------------------------ the answers
def subject(run: Path, entry: Mapping[str, Any], row: Mapping[str, Any], prompt: str) -> QU.Subject:
    """What the checks know of an asked site: its line of the order, the packet of its prompt and
    the full articles beside it."""
    packet = prompt.split(PACKET_MARK, 1)[1]
    folder = run / ARTICLES / row["batch_id"]
    texts = [packet, *((folder / name).read_text(encoding="utf-8") for name in row["articles"])]
    return QU.Subject(
        site_id=row["site_id"],
        name=row["name"],
        site_type=row["site_type"],
        country=row["country"],
        band=row["band"],
        sentences=tuple(row["sentences"]),
        card=row["card"],
        empty=frozenset(row["empty"]),
        neighbours=tuple(row["neighbours"]),
        types=tuple(entry["types"]),
        borderline=row["borderline"],
        record=P.record_of(packet),
        texts=tuple(texts),
    )


def _prompt(handoff: Path, batch_id: str, site_id: str) -> str:
    path = handoff / OH.prompt_relpath(batch_id, QU.STAGE, site_id)
    return path.read_bytes().decode("utf-8")


def record(
    run: Path,
    handoff: Path,
    batch_id: str,
    *,
    agent: str,
    model: str,
    answers: Any,
    clock: Callable[[], str] = now,
) -> dict[str, Any]:
    """Check every answer of a batch; record them all, or none and name every problem."""
    RO.require_model(QU.ROLE, model)
    by = RO.answered_by(QU.ROLE, agent)
    entry = round_of(run, handoff)
    rows = batch_rows(run, entry["round"], batch_id)
    if not isinstance(answers, list) or not all(isinstance(a, dict) for a in answers):
        raise ReviewError("the file is not a JSON list of objects, one per site")
    given = Counter(str(a.get("site_id")) for a in answers)
    asked = [row["site_id"] for row in rows]
    problems = [f"{sid}: not a site of batch {batch_id}" for sid in given if sid not in asked]
    problems += [f"{sid}: answered {n} times" for sid, n in given.items() if n > 1]
    by_id = {a.get("site_id"): a for a in answers}
    texts: dict[str, str] = {}
    for row in rows:
        sid = row["site_id"]
        where = f"SITE {row['place']} {row['name']}"
        if sid not in by_id:
            problems.append(f"{where}: no answer")
            continue
        try:
            QU.check_answer(by_id[sid], subject(run, entry, row, _prompt(handoff, batch_id, sid)))
        except QU.AnswerRefused as exc:
            problems += [f"{where}: {problem}" for problem in exc.problems]
        texts[sid] = json.dumps(by_id[sid], ensure_ascii=False, sort_keys=True)
        stored = handoff / OH.answer_relpath(batch_id, QU.STAGE, sid)
        if stored.exists() and json.loads(stored.read_text(encoding="utf-8"))["text"] != texts[sid]:
            problems.append(f"{where}: another answer is recorded already")
    if problems:
        return {"recorded": 0, "problems": problems}
    wrote = [
        OH.write_answer(
            handoff, batch_id=batch_id, stage=QU.STAGE, label=sid, text=text, answered_by=by,
            model=OH.ANSWER_MODELS[model], now=clock,
        )
        for sid, text in texts.items()
    ]  # fmt: skip
    return {"recorded": len(texts), "new": sum(wrote), "batch_id": batch_id}


def import_round(run: Path, handoff: Path) -> dict[str, Any]:
    """The complete batches of a round that `REVIEW.jsonl` does not hold yet, checked once more."""
    entry = round_of(run, handoff)
    known = reviewed(run)
    done = imported(run)
    by_batch: dict[str, list[dict[str, Any]]] = {}
    for row in order_rows(run, entry["round"]):
        by_batch.setdefault(row["batch_id"], []).append(row)
    fresh: list[dict[str, Any]] = []
    open_batches = []
    for batch_id, rows in by_batch.items():
        if (entry["round"], batch_id) in done:
            continue
        paths = [handoff / OH.answer_relpath(batch_id, QU.STAGE, row["site_id"]) for row in rows]
        if not all(path.exists() for path in paths):
            open_batches.append(batch_id)
            continue
        for row in rows:
            sid = row["site_id"]
            prompt = _prompt(handoff, batch_id, sid)
            answer = OH.read_answer(
                handoff, batch_id=batch_id, stage=QU.STAGE, label=sid, prompt=prompt
            )
            problem = RO.answer_problem(
                answer.answered_by, answer.model, answered_at=answer.answered_at
            )
            if RO.role_of(answer.answered_by) != QU.ROLE:
                problem = f"{answer.answered_by!r} did not answer as {QU.ROLE}"
            if problem is not None:
                raise ReviewError(f"{batch_id}/{sid}: {problem}")
            checked = QU.check_answer(json.loads(answer.text), subject(run, entry, row, prompt))
            fresh.append(
                {
                    "site_id": sid,
                    "name": row["name"],
                    "round": entry["round"],
                    "batch_id": batch_id,
                    "at": answer.answered_at,
                    "by": answer.answered_by,
                    "model": answer.model,
                    "read_at": entry["read_at"],
                    "lane": row["lane"],
                    "description_sha256": row["description_sha256"],
                    "card": row["card"],
                    "picture_id": row["picture_id"],
                    "handoff": handoff.resolve().as_posix(),
                    **checked,
                }
            )
    if fresh:
        common.write_jsonl(run / REVIEW, [*known, *fresh])
    statuses = Counter(
        f"{aspect}:{status}"
        for row in fresh
        for aspect, found in row["aspects"].items()
        if (status := QU.finding_status(found)) is not None
    )
    return {
        "imported": len(fresh),
        "rows": len(known) + len(fresh),
        "open_batches": len(open_batches),
        "findings": dict(sorted(statuses.items())),
    }


# ------------------------------------------------------------------------------------ the lists
def latest(rows: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """Site id -> its row of the latest round."""
    out: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        known = out.get(row["site_id"])
        if known is None or row["round"] > known["round"]:
            out[row["site_id"]] = row
    return out


def _reasons(entry: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The parts of an aspect that carry a finding: its bad sentences or claims, else itself."""
    listed = [*entry.get("sentences", []), *entry.get("claims", [])]
    bad = [part for part in listed if part["status"] != QU.OK]
    return bad or [entry]


def findings(
    rows: Iterable[Mapping[str, Any]],
    *,
    aspect: str | None = None,
    status: str | None = None,
    why: str | None = None,
) -> list[dict[str, Any]]:
    """One row per site and aspect with a finding; `why` keeps only the parts with that reason."""
    out = []
    for row in latest(rows).values():
        for name, entry in row["aspects"].items():
            found = QU.finding_status(entry)
            if found is None or (aspect and name != aspect) or (status and found != status):
                continue
            parts = [p for p in _reasons(entry) if why is None or p.get("why") == why]
            if not parts:
                continue
            out.append(
                {
                    "site_id": row["site_id"],
                    "name": row["name"],
                    "round": row["round"],
                    "at": row["at"],
                    "aspect": name,
                    "status": found,
                    "coherent": entry.get("coherent"),
                    "detail": entry.get("detail"),
                    "findings": parts,
                }
            )
    return out


def cmd_findings(args: argparse.Namespace) -> dict[str, Any]:
    rows = reviewed(args.run)
    if args.aspect == QU.NEEDS_WEB:
        found = [
            {"site_id": r["site_id"], "name": r["name"], "claims": r[QU.NEEDS_WEB]}
            for r in latest(rows).values()
            if r[QU.NEEDS_WEB]
        ]
        tally: Counter[str] = Counter({QU.NEEDS_WEB: len(found)})
    else:
        found = findings(rows, aspect=args.aspect, status=args.status, why=args.why)
        tally = Counter(f"{f['aspect']}:{f['status']}" for f in found)
    ids = list(dict.fromkeys(f["site_id"] for f in found))
    if args.out is not None:
        common.write_jsonl(args.out, found)
    if args.ids is not None:
        _write_text(args.ids, "".join(f"{sid}\n" for sid in ids))
    return {"findings": len(found), "sites": len(ids), "by": dict(sorted(tally.items()))}


def prune(run: Path) -> dict[str, Any]:
    """Delete what only an answering agent read, batch by batch, once the batch is imported. The
    questions, answers, order and review stay; the articles stand in the wiki cache."""
    done = imported(run)
    gone, freed = 0, 0
    for entry in rounds(run):
        for row in order_rows(run, entry["round"]):
            if (entry["round"], row["batch_id"]) not in done:
                continue
            folders = [run / PACKETS / row["batch_id"], run / ARTICLES / row["batch_id"]]
            files = [path for folder in folders for path in sorted(folder.glob("*.txt"))]
            files += [run / row["sheet"]] if row["sheet"] else []
            for path in files:
                if path.exists():
                    freed += path.stat().st_size
                    path.unlink()
                    gone += 1
            for folder in folders:
                if folder.exists():
                    folder.rmdir()
    return {"deleted": gone, "bytes": freed, "batches_imported": len(done)}


# ------------------------------------------------------------------------------------ the CLI
def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    parser = argparse.ArgumentParser(
        prog="site-review", description=(__doc__ or "").splitlines()[0]
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def command(
        name: str, *, handoff: bool = False, batch: bool = False
    ) -> argparse.ArgumentParser:
        made = sub.add_parser(name)
        made.add_argument("--run", type=Path, required=True)
        if handoff:
            made.add_argument("--handoff", type=Path, required=True)
        if batch:
            made.add_argument("--batch-id", required=True)
        return made

    command("snapshot")
    made = command("export", handoff=True)
    made.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    made.add_argument("--sites", type=Path, help="site ids, one per line")
    made.add_argument("--batches", type=int, help="only the first N batches (a trial)")
    made.add_argument("--wiki-cache", type=Path)
    made.add_argument("--harvest", type=Path)
    made.add_argument("--runs", type=Path, help="the lane WC runs (FINAL.jsonl)")
    made.add_argument("--store", type=Path, help="the offsite copy of the picture tree")
    command("pictures")
    command("brief", handoff=True, batch=True)
    made = command("record", handoff=True, batch=True)
    made.add_argument("--answered-by", required=True)
    made.add_argument("--model", required=True, choices=list(OH.NEW_ANSWER_MODELS))
    made.add_argument("--file", type=Path, required=True)
    command("import", handoff=True)
    made = command("findings")
    made.add_argument("--aspect", choices=[*QU.ASPECTS, QU.NEEDS_WEB])
    made.add_argument("--status", choices=[QU.WRONG, QU.UNCLEAR, QU.MISSING])
    made.add_argument("--why")
    made.add_argument("--out", type=Path, help="the findings, one JSON line each")
    made.add_argument("--ids", type=Path, help="their site ids, one per line")
    command("prune")
    args = parser.parse_args(argv)
    run: Path = args.run
    if args.command == "brief":
        print(brief(run, args.handoff, args.batch_id))
        return 0
    result: dict[str, Any]
    if args.command == "snapshot":
        result = snapshot(run)
    elif args.command == "export":
        root = common.main_checkout()
        result = export(
            run.resolve(),
            args.handoff,
            wiki=WikiIndex.load(args.wiki_cache or root / CACHE_SUBDIR),
            harvest=P.Harvest(args.harvest or root / HARVEST_SUBDIR),
            evidence=P.Evidence(args.runs or root / WC_RUNS_SUBDIR),
            store=Images(STORES if args.store is None else (args.store,)),
            batch_size=args.batch_size,
            sites=None if args.sites is None else read_ids(args.sites),
            batches=args.batches,
        )
    elif args.command == "pictures":
        result = pictures(run)
    elif args.command == "record":
        answers = json.loads(args.file.read_text(encoding="utf-8"))
        result = record(
            run, args.handoff, args.batch_id,
            agent=args.answered_by, model=args.model, answers=answers,
        )  # fmt: skip
        if result.get("problems"):
            print("NOT RECORDED:", *result["problems"], sep="\n  ", file=sys.stderr)
            print(json.dumps({"recorded": 0, "problems": len(result["problems"])}))
            return 1
    elif args.command == "import":
        result = import_round(run, args.handoff)
    elif args.command == "findings":
        result = cmd_findings(args)
    else:
        result = prune(run)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
