"""What one review question shows: the record as the page shows it, and what is on disk about the site.

Nothing here touches the network or production. The sources, each read as the lane that built it
left it:

* `snapshot rows` - `run.py snapshot`, one line per visible site;
* `Evidence` - the last accepted sentence check of a lane L or N text (and of a repaired W or S one):
  the `FINAL.jsonl` of the run the live check record names, matched to the live sentences by their
  exact words (`phase4/wc4.checked_sentences`, the split that check used);
* `Harvest` - the Wikidata items on disk (`fields/harvest.py`: `entities/`, `CLASSES.json`,
  `ITEM_LABELS.json`, the articles' coordinates in `enwiki/`);
* the shared Wikipedia cache (`identity/wiki.WikiIndex`);
* the offsite copy of the pictures (`gallery_audit/vision.Images`: exact-case names).
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_HERE = Path(__file__).resolve()
for _root in (str(_HERE.parents[3]), str(_HERE.parents[1])):
    if _root not in sys.path:
        sys.path.insert(0, _root)

from fields import harvest as H  # noqa: E402
from identity import common  # noqa: E402
from identity import scope_judge as SJ  # noqa: E402
from identity.wiki import CachedPage, WikiIndex, article_url, url_page  # noqa: E402
from phase4 import wc4 as W4  # noqa: E402

from pipeline.normalizers.dates import label_borderline, window_date  # noqa: E402
from pipeline.utils.text import categorize_period  # noqa: E402

#: Characters of the article a packet carries: a text taken from the article needs less of it.
ARTICLE_CHARS = 14_000
ARTICLE_CHARS_TAKEN = 7_000
#: The lanes whose sentences are taken word for word from the pinned article (Phase 4).
TAKEN_LANES = frozenset({"W", "S"})
#: A line longer than this is wrapped: a reading tool may cut long lines.
WRAP_CHARS = 1_200
QUOTE_CHARS = 400
FIELD_QUOTES = 2
FIELD_QUOTE_CHARS = 260
MAX_ALIASES = 12
MAX_NEIGHBOURS = 12
MAX_ITEM_LABELS = 6
SECOND_ARTICLE_CHARS = 1_500
#: The fields whose last journalled write may carry its source's quote.
EVIDENCE_FIELDS = ("site_type", "period_start", "lat", "source_url")
#: Closing sections of an article that hold no statement about the site.
_CLOSING = frozenset(
    {
        "see also", "gallery", "notes", "references", "citations", "footnotes", "sources",
        "bibliography", "further reading", "external links", "notes and references",
        "sources and external links", "references and sources",
        # the articles of the other languages, for a site without an English one
        "voir aussi", "notes et références", "références", "annexes", "bibliographie",
        "liens externes", "articles connexes", "véase también", "referencias", "notas",
        "bibliografía", "enlaces externos", "notas y referencias", "ver também", "referências",
        "ligações externas", "note", "bibliografia", "voci correlate", "altri progetti",
        "collegamenti esterni", "siehe auch", "einzelnachweise", "weblinks", "literatur",
        "anmerkungen", "literatur und weblinks", "zie ook", "externe links", "bronnen",
    }
)  # fmt: skip
_HEADING = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")
#: Wikidata statements a reviewer can use, with the word the packet prints.
STATEMENTS = (
    ("P31", "is a"),
    ("P361", "part of"),
    ("P131", "located in"),
    ("P17", "country"),
    ("P2348", "period"),
    ("P571", "beginning"),
    ("P576", "end"),
)
_PRECISION = {6: "millennium", 7: "century", 8: "decade", 9: "year", 10: "month", 11: "day"}


class PacketError(RuntimeError):
    """A source is not what the packet needs; nothing is written from it."""


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def wrap(text: str, width: int = WRAP_CHARS) -> str:
    """Lines longer than `width` broken at a space. A quote is compared with whitespace folded, so a
    break changes nothing it could match."""
    out: list[str] = []
    for line in text.split("\n"):
        while len(line) > width:
            at = line.rfind(" ", 0, width)
            if at <= 0:
                break
            out.append(line[:at])
            line = line[at + 1 :]
        out.append(line)
    return "\n".join(out)


def cut(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " [cut]"


# ---------------------------------------------------------------------------------- the evidence
class Evidence:
    """The accepted sentence checks: `quotes(row)` lists, per live sentence, the quotes and URLs of
    the check the live record names."""

    def __init__(self, runs: Path) -> None:
        self.runs = runs
        self._rows: dict[str, dict[str, dict[str, Any]]] = {}

    def _run(self, run: str) -> dict[str, dict[str, Any]]:
        if run not in self._rows:
            path = self.runs / run / "FINAL.jsonl"
            if not path.exists():
                raise PacketError(f"{path} is missing: a live check record names this run")
            self._rows[run] = {row["site_id"]: row for row in common.read_jsonl(path)}
        return self._rows[run]

    def quotes(
        self, row: Mapping[str, Any], sentences: Sequence[str]
    ) -> list[list[dict[str, str]]]:
        record = row["description_check"]
        final = self._run(record["run"]).get(row["site_id"])
        if final is None:
            raise PacketError(f"{row['site_id']}: run {record['run']} holds no text of this site")
        by_number = {s["n"]: s for s in final["evidence"]["sentences"]}
        by_text = {d["text"]: d["n"] for d in final["decisions"] if d["text"] is not None}
        out: list[list[dict[str, str]]] = []
        for sentence in sentences:
            checked = by_number.get(by_text.get(sentence, -1), {"quotes": []})
            out.append(
                [
                    {"url": q["url"], "quote": q["quote"]}
                    for q in checked["quotes"]
                    if q["outcome"] == "found"
                ]
            )
        return out


# ---------------------------------------------------------------------------------- Wikidata
class Harvest:
    """The harvested items on disk and what a packet prints of one."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.classes = json.loads((root / "CLASSES.json").read_text(encoding="utf-8"))
        self.labels = json.loads((root / H.ITEM_LABELS_FILE).read_text(encoding="utf-8"))
        self._names: dict[str, str | None] = {}

    def entity(self, qid: str) -> dict[str, Any] | None:
        path = H.entity_path(self.root, qid)
        return H.load_entity(self.root, qid) if path.exists() else None

    def label(self, qid: str) -> str | None:
        """The English label of an item on disk, or `None` when nothing on disk names it."""
        for known in (self.classes, self.labels):
            if qid in known and known[qid].get("label"):
                return str(known[qid]["label"])
        if qid not in self._names:
            entity = self.entity(qid)
            self._names[qid] = None if entity is None else _english(entity, "labels")
        return self._names[qid]

    def article_point(self, qid: str) -> dict[str, float] | None:
        page = H.load_enwiki(self.root, qid)
        if page is None or page.get("lat") is None:
            return None
        return {"lat": page["lat"], "lon": page["lon"]}


def _english(entity: Mapping[str, Any], part: str) -> str | None:
    value = (entity.get(part) or {}).get("en")
    return None if value is None else str(value["value"])


def _values(entity: Mapping[str, Any], prop: str) -> list[Any]:
    """The values of a property's statements, the deprecated ones left out, preferred ones first."""
    claims = [c for c in entity.get("claims", {}).get(prop, []) if c["rank"] != "deprecated"]
    claims.sort(key=lambda c: c["rank"] != "preferred")
    snaks = [c["mainsnak"] for c in claims]
    return [s["datavalue"]["value"] for s in snaks if s["snaktype"] == "value"]


def time_text(value: Mapping[str, Any]) -> str:
    """A Wikidata time as year and precision: `-500 (century)`, `1864 (year)`."""
    match = re.match(r"([+-])0*(\d+)-", value["time"])
    if match is None:
        raise PacketError(f"{value['time']!r} is not a Wikidata time")
    year = int(match.group(2)) * (-1 if match.group(1) == "-" else 1)
    return f"{year} ({_PRECISION.get(value['precision'], 'very rough')})"


def item_point(entity: Mapping[str, Any]) -> dict[str, float] | None:
    values = _values(entity, "P625")
    return {"lat": values[0]["latitude"], "lon": values[0]["longitude"]} if values else None


def _statement(harvest: Harvest, entity: Mapping[str, Any], prop: str) -> str:
    values = _values(entity, prop)
    if prop in ("P571", "P576"):
        return ", ".join(time_text(v) for v in values)
    names = [harvest.label(v["id"]) for v in values[:MAX_ITEM_LABELS]]
    return ", ".join(name for name in names if name)


def _distance(row: Mapping[str, Any], point: Mapping[str, float]) -> str:
    metres = common.metres(row, point)
    far = f"{metres:.0f} m" if metres < 1000 else f"{metres / 1000:.1f} km"
    return f"{point['lat']:.4f}, {point['lon']:.4f}: {far} from our point"


# ---------------------------------------------------------------------------------- the article
def body(text: str) -> str:
    """The article without its closing sections (references, links, gallery) and its blank runs."""
    out: list[str] = []
    closing = False
    for line in text.split("\n"):
        heading = _HEADING.match(line.strip())
        if heading and len(heading.group(1)) == 2:
            closing = heading.group(2).casefold() in _CLOSING
        if closing or not line.strip():
            continue
        out.append(f"== {heading.group(2)} ==" if heading else line.rstrip())
    return "\n".join(out)


def start_of(text: str, limit: int) -> str:
    """The first `limit` characters, up to the last line or sentence end in them."""
    if len(text) <= limit:
        return text
    head = text[:limit]
    at = max(head.rfind("\n"), head.rfind(". ") + 1)
    return head[: at if at > limit // 2 else limit]


def _title_key(title: str) -> str:
    return title.replace("_", " ").casefold()


def site_articles(row: Mapping[str, Any], wiki: WikiIndex) -> list[CachedPage]:
    """The site's cached articles: the one the page links first, then English, then the others."""
    linked = url_page(row["source_url"] or "")
    pages = sorted(
        wiki.site_pages(row["site_id"]),
        key=lambda p: (
            linked is None or (p.lang, _title_key(p.title)) != (linked[0], _title_key(linked[1])),
            p.lang != "en",
        ),
    )
    # a title that redirects to another cached title is the same article twice
    first: dict[tuple[str, str], CachedPage] = {}
    for page in pages:
        first.setdefault((page.lang, _title_key(page.resolved_title or page.title)), page)
    return list(first.values())


def missing_articles(row: Mapping[str, Any], wiki: WikiIndex) -> list[CachedPage]:
    return [page for page in wiki.by_site.get(row["site_id"], []) if page.missing]


# ---------------------------------------------------------------------------------- the picture
def commons_title(picture: Mapping[str, Any]) -> str:
    """The Commons title of the shown picture: the row's, else the file name its page or URL names."""
    if picture.get("title"):
        return str(picture["title"])
    address = picture.get("commons_page_url") or picture.get("url")
    if not address:
        return str(picture["filename"])
    name = unquote(address.rstrip("/").rsplit("/", 1)[-1]).replace("_", " ")
    return name.removeprefix("File:")


# ---------------------------------------------------------------------------------- the packet
@dataclass(frozen=True)
class Packet:
    """One rendered packet, with what the machine checks need of it."""

    text: str
    sentences: tuple[str, ...]
    #: The full articles the packet cuts or only names: `(file name, text)`.
    articles: tuple[tuple[str, str], ...]


def lane_of(row: Mapping[str, Any]) -> str | None:
    """The lane of the live text, `None` without a text; `L` for one without a provenance (the six
    March texts no lane marked)."""
    if not row["description"]:
        return None
    return str((row["description_provenance"] or {}).get("lane") or "L")


def first_group(row: Mapping[str, Any]) -> bool:
    """A lane L or N text or none at all: asked before the Wikipedia-based ones (O31)."""
    return lane_of(row) not in TAKEN_LANES


def scope_line(row: Mapping[str, Any]) -> str:
    """The window of the site's region (owner decision D58), as the scope lane states it."""
    region, cutoff = SJ.cutoff_of({**row, "id": row["site_id"]})
    note = SJ.CUTOFF_NOTES.get(region, SJ.REST_NOTE)
    tested = window_date(row)
    line = f"{note}. Date tested: {'none' if tested is None else tested}"
    if tested is not None and tested > cutoff:
        line += f", past the cutoff {cutoff}"
    if label_borderline(row):
        line += (
            ". Dated 500 to 1500 where Byzantium, the Crusaders or the Norse once ruled: it stays "
            "unless its subject is theirs"
        )
    return line


def _record(row: Mapping[str, Any]) -> list[str]:
    start, end = row["period_start"], row["period_end"]
    when = "(empty)"
    if start is not None:
        when = f"band {categorize_period(start)} (start {start}" + (f", end {end})" if end else ")")
    aliases = [a for a in row["aliases"] if a != row["name"]]
    more = f" and {len(aliases) - MAX_ALIASES} more" if len(aliases) > MAX_ALIASES else ""
    return [
        f"name: {row['name']}",
        f"other names: {'; '.join(aliases[:MAX_ALIASES]) or '(none)'}{more}",
        f"country: {row['country'] or '(empty)'}   type: {row['site_type'] or '(empty)'}",
        f"period: {when}   label: {row['period_name'] or '(none)'}",
        f"point: {row['lat']:.5f}, {row['lon']:.5f}",
        f"source_url: {row['source_url'] or '(empty)'}",
        f"scope: {scope_line(row)}",
    ]


def field_quotes(row: Mapping[str, Any]) -> list[str]:
    out = []
    for name in EVIDENCE_FIELDS:
        found = (row["field_evidence"] or {}).get(name)
        if not found:
            continue
        label = "point" if name == "lat" else "period" if name == "period_start" else name
        for quote in found["quotes"][:FIELD_QUOTES]:
            out.append(f'{label}: "{cut(quote["quote"], FIELD_QUOTE_CHARS)}" ({quote["url"]})')
        if found.get("rule"):
            out.append(f"{label}: set by a rule from the 2025 import, no source dates the place")
    return out


def _description(row: Mapping[str, Any], evidence: Evidence) -> tuple[list[str], tuple[str, ...]]:
    if not row["description"]:
        return ["DESCRIPTION: (empty)"], ()
    sentences = W4.checked_sentences(row["description"])
    lane, record = lane_of(row), row["description_check"]
    checked = record is not None and record["desc_sha256"] == sha(row["description"])
    quotes = evidence.quotes(row, sentences) if checked else [[] for _ in sentences]
    if lane in TAKEN_LANES:
        source = row["description_provenance"]["sources"][0]
        head = f"taken word for word from {source['url']}, some words cut"
    else:
        head = (
            "written by an AI, then checked on the web"
            if checked
            else "written by an AI, unchecked"
        )
    lines = [f"DESCRIPTION ({head})"]
    for number, (sentence, found) in enumerate(zip(sentences, quotes, strict=True), start=1):
        lines.append(f"[{number}] {sentence}")
        lines += [f'     "{cut(q["quote"], QUOTE_CHARS)}" ({q["url"]})' for q in found]
        if not found and lane not in TAKEN_LANES:
            lines.append("     (no quote on record)")
    return lines, sentences


def _picture(row: Mapping[str, Any], cell: str | None) -> list[str]:
    picture = row["picture"]
    if picture is None:
        return ["PICTURE: (empty)"]
    where = f"{cell}" if cell else "not local, judge the title"
    return [
        f"PICTURE: {where}",
        f"title: {commons_title(picture)}   author: {picture.get('author') or '(none)'}   "
        f"licence: {picture.get('license') or '(none)'}",
    ]


def _wikidata(row: Mapping[str, Any], harvest: Harvest) -> list[str]:
    if not row["qids"]:
        return ["WIKIDATA: no item linked"]
    lines = []
    for qid in row["qids"]:
        entity = harvest.entity(qid)
        if entity is None:
            lines.append(f"WIKIDATA {qid}: not in the local harvest")
            continue
        label = _english(entity, "labels") or "(no English label)"
        lines.append(
            f"WIKIDATA {qid}: {label} - {_english(entity, 'descriptions') or '(no description)'}"
        )
        found = [(word, _statement(harvest, entity, prop)) for prop, word in STATEMENTS]
        lines.append("; ".join(f"{word}: {value}" for word, value in found if value))
        point = item_point(entity)
        if point is not None:
            lines.append(f"item's point {_distance(row, point)}")
        article = harvest.article_point(qid)
        if article is not None:
            title = entity.get("sitelinks", {}).get("enwiki", {}).get("title")
            lines.append(f"point of its English article {title!r} {_distance(row, article)}")
    return [line for line in lines if line]


def _articles(
    row: Mapping[str, Any], wiki: WikiIndex, article_dir: str, limit: int
) -> tuple[list[str], list[tuple[str, str]]]:
    lines: list[str] = []
    files: list[tuple[str, str]] = []
    pages = site_articles(row, wiki)
    for number, page in enumerate(pages, start=1):
        full = page.text()
        shown = body(full)
        title = page.resolved_title or page.title
        head = f"{'ARTICLE' if number == 1 else 'SECOND ARTICLE'} {article_url(page.lang, title)}"
        if _title_key(title) != _title_key(page.title):
            head += f" (redirected from {page.title!r})"
        room = limit if number == 1 else SECOND_ARTICLE_CHARS
        if len(shown) > room:
            name = f"{row['site_id']}-{number}.txt"
            files.append((name, wrap(full)))
            head += f"\nCut here at {room} of {len(shown)} characters. Full article: {article_dir}/{name}"
        lines += [head, start_of(shown, room)]
    for page in missing_articles(row, wiki):
        lines.append(f"ARTICLE {article_url(page.lang, page.title)}: this page does not exist")
    return lines or ["ARTICLE: none on disk"], files


def _neighbours(row: Mapping[str, Any]) -> list[str]:
    near = row["neighbours"]
    if not near:
        return ["NEIGHBOURS on the map within 2 km: none"]
    head = "NEIGHBOURS on the map within 2 km, or with the same Wikidata item"
    if len(near) > MAX_NEIGHBOURS:
        head += f" (the nearest {MAX_NEIGHBOURS} of {len(near)})"
    return [head] + [
        f"{n['id'][:8]} {n['name']} ({n['site_type'] or 'no type'}), {n['metres']:.0f} m"
        + (", same item" if n.get("same_item") else "")
        for n in near[:MAX_NEIGHBOURS]
    ]


def render(
    row: Mapping[str, Any],
    *,
    number: int,
    cell: str | None,
    evidence: Evidence,
    harvest: Harvest,
    wiki: WikiIndex,
    article_dir: str,
) -> Packet:
    """The packet of one site, `number` its place in the batch and `cell` where its picture is."""
    description, sentences = _description(row, evidence)
    taken = lane_of(row) in TAKEN_LANES
    articles, files = _articles(
        row, wiki, article_dir, ARTICLE_CHARS_TAKEN if taken else ARTICLE_CHARS
    )
    why = field_quotes(row)
    blocks = [
        [f"===== SITE {number} | site_id {row['site_id']} ====="],
        _record(row),
        *([["WHY THESE VALUES", *why]] if why else []),
        description,
        [f"CARD: {row['card'] or '(empty)'}"],
        _picture(row, cell),
        _wikidata(row, harvest),
        _neighbours(row),
        articles,
    ]
    text = wrap("\n\n".join("\n".join(block) for block in blocks)) + "\n"
    return Packet(text, tuple(sentences), tuple(files))


def record_of(text: str) -> str:
    """The record's block of a rendered packet: the values under review, no source for them."""
    return text.split("\n\n", 2)[1]


def empty_fields(row: Mapping[str, Any]) -> frozenset[str]:
    """The aspects whose field is empty: exactly these are answered `missing`."""
    empty = {
        "site_type": not row["site_type"],
        "period": row["period_start"] is None,
        "source_url": not row["source_url"],
        "description": not row["description"],
        "card": not row["card"],
        "picture": row["picture"] is None,
    }
    return frozenset(aspect for aspect, is_empty in empty.items() if is_empty)


def same_item(rows: Sequence[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Site id -> the other visible sites that hold the same Wikidata item, near or far."""
    holders: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        for qid in row["qids"]:
            holders[qid].append(row["site_id"])
    out: dict[str, list[str]] = {}
    for row in rows:
        others = {s for qid in row["qids"] for s in holders[qid]} - {row["site_id"]}
        if others:
            out[row["site_id"]] = sorted(others)
    return out
