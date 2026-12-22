"""The two Opus vision stages of the served-image lane, through the handoff (`opus_handoff.py`).

**Stage `served-check`** asks, for one served image, whether it depicts its site or an object from
it (`depicts`), shows only the region or the type (`region_or_type`), or shows another site
(`other_site`). Twelve images per batch agent (`CHECK_PER_BATCH`).

**Stage `served-replace`** asks, for every served image that does not depict its site, which
candidate should replace it: the site's other live gallery rows (`G1`...) and the files of its
Wikidata item that the gallery does not hold - its image (P18) and the first `MEMBERS_CAP` files of
its Commons category (P373) in the API's order (`W1`...). The agent gives every candidate a verdict
and picks the best one it called `depicts` - a `G` candidate whenever one depicts the site, because
only a gallery row can become the page's picture - or none. Candidates are packed by image count
(`REPLACE_IMAGES_PER_BATCH`), a site never split. A `W` file is a candidate only as a still
picture, shown as its Commons rendering (`commons.picture_url`) - the URL the thumbnail becomes
when it is picked. A category file that is no still picture (a PDF, a video, a sound: `cmtype=file`
lists them all) or whose rendering Commons does not serve is listed in `EXPORT_REPLACE.json`
(`unavailable`, by site), never shown and never a reason to stop.

**Stage `served-confirm`** (population `review` only) asks the replacement question once more, word
for word, of another agent that knows nothing of the first answer. A picture is moved or removed on
two answers: the served one has them from the review and the check, every other one gets its second
here (`candidate_verdict`, read by `plan.py`).

**Which served images are checked (`--population`).** The design of 2026-09-26 sent only the
images the pre-check could not confirm. Measured before any code relied on it (200-site sample,
docs/procedures/WD2_SERVED_IMAGE_AND_SCOPE.md): of the 10 served images the fresh acceptance judged
WRONG, the pre-check CONFIRMED 8 - a Wikidata image that is a satellite photo of the whole island,
a view from the hill, a moss photograph and an information panel in the site's own category. So the
default is `all`: every served image is checked; `unconfirmed` is the original design, kept only as
an explicit choice.

**The image bytes** are the ones production serves: a gallery row's file from the offsite copy of
the image tree (`gallery_audit.vision.Images`, the exact-case lookup the gallery audit uses),
accepted only when its size is the row's `file_size_bytes` (all 1,994 live rows of the sample
matched); a thumbnail or a Commons candidate by its URL (`commons.Commons.download`). A thumbnail
whose address serves no picture but names a Commons file Commons still holds as a still picture is
shown through that file's rendering, and the question records the repair - the rendering's URL,
which the thumbnail becomes when the check confirms it (`file_behind`): read on 2026-09-26, all
262 Commons `/thumb/` thumbnails ask a width Commons no longer renders (HTTP 400), while the file
behind them stands - 10 of them are the only image their site serves. Every image is
handed over as `pipeline.video.shorts_select.vlm_bytes` (RGB, longest side 1280, JPEG q85), like
the gallery audit's. A file that cannot be found or read stops the export - never a skip.

Each question is recorded when it is exported (`QUESTIONS_CHECK.jsonl`, `QUESTIONS_REPLACE.jsonl` in
the run directory); the import re-renders every prompt from its record and refuses one that is not
the prompt the manifest names, reads every answer through `opus_handoff.read_answer`, parses it with
the same parser `check-answer` runs, and writes `CHECK.jsonl` / `REPLACE.jsonl`. `EXPORT_CHECK.json`
pins the pre-check it was exported from (`precheck_sha256`): the check's import, the replacement
export and the plan refuse a `PRECHECK.jsonl` that is not that one.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve()
ROOT = _HERE.parents[3]
for _path in (ROOT, ROOT / "scripts" / "remediation"):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import opus_handoff as OH  # noqa: E402
import roles as RO  # noqa: E402 - the D6 registry: which model answers in which role
import web_rules as WR  # noqa: E402 - what an agent may take from the cache, and how it fetches
from gallery_audit.vision import Images, VisionError, pilot  # noqa: E402
from phase3.fetch_stage import write_once  # noqa: E402 - the handoff's one write rule
from phase3.run import read_jsonl  # noqa: E402 - the one JSONL reader

from pipeline.video.shorts_select import vlm_bytes  # noqa: E402
from served_image import precheck as PC  # noqa: E402
from served_image import state as ST  # noqa: E402
from served_image.commons import (  # noqa: E402
    OK,
    Commons,
    Unfetchable,
    Unreachable,
    picture_url,
)

STAGE_CHECK = "served-check"
STAGE_REPLACE = "served-replace"
STAGE_CONFIRM = "served-confirm"
CHECK_PER_BATCH = 12
REPLACE_IMAGES_PER_BATCH = 36
MEMBERS_CAP = 12

DEPICTS = "depicts"
REGION_OR_TYPE = "region_or_type"
OTHER_SITE = "other_site"
VERDICTS = (DEPICTS, REGION_OR_TYPE, OTHER_SITE)
#: A CHECK.jsonl verdict no agent gives: the served thumbnail's address serves no picture
#: (`commons.Unfetchable`). Such an image depicts nothing, so it goes to the replacement stage.
UNFETCHABLE = "unfetchable"
MECHANICAL = "served_image/vision.py (no picture to show)"
#: An `unavailable` Wikidata file that Commons holds but that is no still picture (its MIME type
#: in `detail`). The two other statuses there: `commons.MISSING`, and `UNFETCHABLE` - a rendering
#: Commons names but does not serve (the refusal in `detail`).
NOT_A_PICTURE = "not a picture"

ALL = "all"
UNCONFIRMED_ONLY = "unconfirmed"
#: D15 (2026-10-08): the sites named by `--sites`, checked again with the richer prompt
#: (`RECHECK_PROMPT_ID`: `CHECK_PROMPT_V4` since D127). A `region_or_type` verdict keeps the hero here (the owner's 2025 link); only
#: `other_site` goes on to the replacement stage.
RECHECK = "recheck"
#: The site review of 2026-12-21: pictures it called wrong or unclear, checked on the web with the
#: re-check's prompt. The review is the first verdict and this check the second, and a picture is
#: replaced or removed only when both say it is not this site (`needs_replacement`).
REVIEW = "review"
POPULATIONS = (ALL, UNCONFIRMED_ONLY, RECHECK, REVIEW)
#: The populations that ask the re-check's prompt: named sites, their context, `RECHECK_ROLE`.
RECHECKS = (RECHECK, REVIEW)
#: A first verdict that decides nothing: the review could not say what the picture shows.
UNCLEAR = "unclear"
#: What the two verdicts on a review picture come to (`review_result`).
SHOWS_SITE, OWNER_KEPT, UNSETTLED, DENIED = (
    "shows the site",
    "owner link kept",
    "unsettled",
    "denied",
)
#: The role (`roles.ROLES`, owner decision D6) that judges a recheck, in both of its stages: the
#: shared `adversarial` role - Sonnet 5.5 high since D36, calibrated for the image lane in
#: `image-roles-v1` and moved up only if that fails (D45/D51). The export records it; `brief`,
#: the import and the plan hold the run to it, so an answer by another model cannot drive the swap
#: of an owner-linked hero.
RECHECK_ROLE = "image_adversarial"

QUESTIONS_CHECK = "QUESTIONS_CHECK.jsonl"
QUESTIONS_REPLACE = "QUESTIONS_REPLACE.jsonl"
EXPORT_CHECK = "EXPORT_CHECK.json"
EXPORT_REPLACE = "EXPORT_REPLACE.json"
CHECK = "CHECK.jsonl"
REPLACE = "REPLACE.jsonl"
QUESTIONS_CONFIRM = "QUESTIONS_CONFIRM.jsonl"
EXPORT_CONFIRM = "EXPORT_CONFIRM.json"
CONFIRM = "CONFIRM.jsonl"
#: Each stage's questions, export record and answers in the run directory.
STAGE_FILES = {
    STAGE_CHECK: (QUESTIONS_CHECK, EXPORT_CHECK, CHECK),
    STAGE_REPLACE: (QUESTIONS_REPLACE, EXPORT_REPLACE, REPLACE),
    STAGE_CONFIRM: (QUESTIONS_CONFIRM, EXPORT_CONFIRM, CONFIRM),
}

GALLERY_CANDIDATE = "gallery"
COMMONS_CANDIDATE = "commons"

MAX_TEXT = 400
#: Where production serves its local files - read only for a thumbnail no image row names.
PRODUCTION_ORIGIN = "https://ancientnerds.com"

_VERDICT_TERMS = """depicts: the picture shows this site itself - its remains, structures, excavation or rock art, or a setting in which the site is recognisable - or an object found at this site. A drawing, plan or reconstruction of this site counts.
region_or_type: the picture shows only the region, island, landscape, town or country around the site, a view from the site, a map, a generic example of the site's type, a portrait, a museum object that is not from this site, an information panel, plants or animals, or anything else in which this site is not what is shown.
other_site: the picture shows another archaeological site or monument - a namesake elsewhere, a neighbour, a comparison."""

#: The verdict terms of the re-check from owner decision D116 (2026-11-06) on: a genuine part of the
#: site now kept in a museum shows the site. `_VERDICT_TERMS` stays the frozen text of the first check
#: (2026-09-30) and of `served-check-v2`, whose recorded questions are read back against it.
_VERDICT_TERMS_D116 = """depicts: the picture shows this site itself - its remains, structures, excavation or rock art, or a setting in which the site is recognisable - or a genuine part of this site or a find from it, also where it is kept now: a gate, a relief, a sculpture or an object of this site in a museum (the Ishtar Gate in Berlin for Babylon) depicts it. A drawing, plan or reconstruction of this site counts.
region_or_type: the picture shows only the region, island, landscape, town or country around the site, a view from the site, a map, a generic example of the site's type, a portrait, a museum object that is not from this site, an information panel, plants or animals, or anything else in which this site is not what is shown.
other_site: the picture shows another archaeological site or monument - a namesake elsewhere, a neighbour, a comparison."""

#: The verdict terms of the re-check from owner decision D127 (2026-11-07) on: an architectural part
#: of the site in a museum always shows the site (D116); a loose find shows it only when the picture
#: itself shows where it comes from. `_VERDICT_TERMS_D116` stays the frozen text of
#: `served-check-v3`: on the clean gold it let a loose find pass on its file page alone, 11 of the 15
#: real errors of the re-check in 200 cases.
_VERDICT_TERMS_D127 = """depicts: the picture shows this site itself - its remains, structures, excavation or rock art, or a setting in which the site is recognisable - or a genuine architectural part of this site, also where it is kept now: a gate, a wall, a frieze, a relief, a mosaic or a sculpture taken from this site and kept in a museum (the Ishtar Gate in Berlin for Babylon) depicts it. A loose find from this site in a museum or a collection - a coin, a vessel, a tool, a figurine, a tablet, a stele or a milestone standing on its own - depicts it only when the picture itself shows where it comes from: a label, a caption or an inscription in the picture that names this site. What only the file page, its categories or a catalogue say about where a loose find comes from does not make the picture show this site. A drawing, plan or reconstruction of this site counts.
region_or_type: the picture shows only the region, island, landscape, town or country around the site, a view from the site, a map, a generic example of the site's type, a portrait, a museum object that is not from this site, a loose find from this site whose provenance the picture itself does not show, an information panel, plants or animals, or anything else in which this site is not what is shown.
other_site: the picture shows another archaeological site or monument - a namesake elsewhere, a neighbour, a comparison."""

CHECK_PROMPT_ID = "served-check-v1"
CHECK_PROMPT = """You check the picture a public page shows as the main image of the archaeological site "{name}" ({site_type}, {country}; latitude {lat}, longitude {lon}).
The site's Wikidata item: {qid}
The picture is the file {image} in the handoff directory. It is served from: {source}

Look at the picture. Where it does not decide the question by itself, research on the web - the picture's Commons file page, the site's Wikipedia article or Wikidata item.

Return JSON only, no prose:
{{"verdict": "depicts" | "region_or_type" | "other_site",
 "shows": "<what the picture shows, at most 20 words>",
 "basis": "<what the verdict rests on - the visible feature, or the page and what it says - at most 40 words>"}}

""" + _VERDICT_TERMS.replace("{", "{{").replace("}", "}}")

CHECK_PROMPT_V2_ID = "served-check-v2"
CHECK_PROMPT_V2 = (
    """You re-check a verdict. The picture {image} is, or is about to become, the main image of the page of the archaeological site "{name}" ({site_type}, {country}; latitude {lat}, longitude {lon}). It comes from: {source}
The site's Wikidata item: {qid}
An earlier check ({earlier_stage}, {earlier_answered_by}) called the picture {earlier_verdict}: {earlier_shows}
The owner linked a picture for this site by hand in 2025: {owner_link}
The site's English Wikipedia article: {wikipedia}; its lead image: {lead}
Its text is cached: read {cache} first
The site's description begins: {description}

Look at the picture itself, then check it against the web: the picture's Commons file page and its categories, the Wikipedia article (the cache first), the Wikidata item. """
    # frozen with its versions v2-v4; the brief says how a page is read since 2026-12-21
    + WR.VERIFIER_RULE_CURL
    + """ You may overturn the earlier verdict or confirm it. Do not confirm it because it was said before, and do not overturn it because the picture looks plausible: a verdict rests on what the picture shows and on what the pages say.
If you answer other_site you must say in "shows" which monument or place the picture shows, and you must have opened the picture's Commons file page or category: put its address (commons.wikimedia.org/...) in "basis".

Return JSON only, no prose:
{{"verdict": "depicts" | "region_or_type" | "other_site",
 "shows": "<what the picture shows, at most 25 words>",
 "basis": "<what the verdict rests on - the visible feature, or the page and what it says - at most 60 words>"}}

"""
    + _VERDICT_TERMS.replace("{", "{{").replace("}", "}}")
)
#: The re-check from D116 on: the v2 question with the D116 verdict terms (`_VERDICT_TERMS_D116`).
CHECK_PROMPT_V3_ID = "served-check-v3"
CHECK_PROMPT_V3 = CHECK_PROMPT_V2.replace(
    _VERDICT_TERMS.replace("{", "{{").replace("}", "}}"),
    _VERDICT_TERMS_D116.replace("{", "{{").replace("}", "}}"),
)
#: The re-check from D127 on: the same question with the D127 verdict terms (`_VERDICT_TERMS_D127`).
CHECK_PROMPT_V4_ID = "served-check-v4"
CHECK_PROMPT_V4 = CHECK_PROMPT_V3.replace(
    _VERDICT_TERMS_D116.replace("{", "{{").replace("}", "}}"),
    _VERDICT_TERMS_D127.replace("{", "{{").replace("}", "}}"),
)
#: The versions of the re-check a recorded question can name, each with its frozen text. A question
#: records the version it asked (`CheckQuestion.recheck_prompt_id`) and is rendered from that text
#: ever after, so a round exported under one version is checked and imported as it was asked when
#: the next version is the code's.
RECHECK_PROMPTS = {CHECK_PROMPT_V3_ID: CHECK_PROMPT_V3, CHECK_PROMPT_V4_ID: CHECK_PROMPT_V4}
#: The version a re-check question exported now asks (D15's check stage and the hero re-check).
RECHECK_PROMPT_ID = CHECK_PROMPT_V4_ID
#: The version of a recorded D15 re-check question that names none: it was exported by the code
#: before `served-check-v4`, whose questions carried no version and asked `served-check-v3` (no D15
#: re-check was exported under `served-check-v2`: until 2026-11-11 the lane's only check export is
#: the first check of 2026-09-30, and D116 moved the code to v3 on 2026-11-06).
RECHECK_PROMPT_UNNAMED = CHECK_PROMPT_V3_ID

REPLACE_PROMPT_V2_ID = "served-replace-v2"
REPLACE_PROMPT_V2 = (
    """{opening}
The site's Wikidata item: {qid}
Choose among these candidates, each a file in the handoff directory:

{candidates}

Look at every candidate. Where a picture alone does not decide it, research on the web.

Return JSON only, no prose:
{{"candidates": {{{labels}}},
 "pick": "<the label of the best candidate you called depicts>" | null,
 "basis": "<what the pick (or null) rests on, at most 40 words>"}}
Every candidate gets one of "depicts", "region_or_type", "other_site":
"""
    + _VERDICT_TERMS.replace("{", "{{").replace("}", "}}")
    + """
pick: a candidate you called depicts that is the best main image of the site - a clear photograph of its remains before a drawing, a plan or an object. {gallery_rule} null only when you called no candidate depicts."""
)
#: The replacement question from 2026-12-21 on: the verdict terms of the re-check (D127), so that a
#: loose museum find the check stage refuses is not handed back by the replacement stage.
REPLACE_PROMPT_V3_ID = "served-replace-v3"
REPLACE_PROMPT_V3 = REPLACE_PROMPT_V2.replace(
    _VERDICT_TERMS.replace("{", "{{").replace("}", "}}"),
    _VERDICT_TERMS_D127.replace("{", "{{").replace("}", "}}"),
)
#: The versions a recorded replacement question can name, each with its frozen text - the rule of
#: `RECHECK_PROMPTS`: a stage is imported in the text it was exported with.
REPLACE_PROMPTS = {
    REPLACE_PROMPT_V2_ID: REPLACE_PROMPT_V2,
    REPLACE_PROMPT_V3_ID: REPLACE_PROMPT_V3,
}
#: The version a replacement question exported now asks.
REPLACE_PROMPT_ID = REPLACE_PROMPT_V3_ID
#: The version of a recorded replacement question that names none: it was exported by the code
#: before `served-replace-v3`, whose questions carried no version.
REPLACE_PROMPT_UNNAMED = REPLACE_PROMPT_V2_ID


def prompt_sha256(template: str) -> str:
    return hashlib.sha256(template.encode("utf-8")).hexdigest()


class AnswerError(ST.StateError):
    """An answer that is not in the stage's exact shape. The problem is printed, never repaired."""


# ------------------------------------------------------------------------------ the images
class Pictures:
    """The bytes a question shows: production's files, handed over as `vlm_bytes`."""

    def __init__(self, images: Images, commons: Commons) -> None:
        self.images = images
        self.commons = commons

    def gallery(self, site_id: str, row: Mapping[str, Any]) -> bytes:
        try:
            path = self.images.path_for(site_id, str(row["filename"]))
        except VisionError as exc:
            raise ST.StateError(f"image {row['id']}: {exc} - refresh the offsite copy") from exc
        size = path.stat().st_size
        if size != row["file_size_bytes"]:
            raise ST.StateError(
                f"image {row['id']}: the offsite file {pilot.shard_for(site_id)}/{path.name} has {size} "
                f"bytes, production's row {row['file_size_bytes']} - refresh the offsite copy"
            )
        return vlm_bytes(path)

    def url(self, url: str) -> bytes:
        path = self.commons.download(url)
        try:
            return vlm_bytes(path)
        except OSError as exc:  # PIL's UnidentifiedImageError is an OSError: a page, not a picture
            raise Unfetchable(f"{url} serves no image: {exc}") from exc


def _image_ref(name: str, data: bytes) -> tuple[str, str]:
    """An image's path relative to the handoff and the sha256 of the bytes shown."""
    return OH.image_relpath(name), hashlib.sha256(data).hexdigest()


def write_image(handoff: Path, name: str, data: bytes) -> tuple[str, str]:
    """A candidate's picture beside the handoff's own images, written once (`write_once`, the
    handoff's own rule): a replace question shows several, and a manifest line names one."""
    relpath, digest = _image_ref(name, data)
    write_once(handoff / relpath, data, source=f"the export of {name}")
    return relpath, digest


# ------------------------------------------------------------------------------ the questions
def _site_fields(site: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "site_id": str(site["id"]),
        "name": str(site["name"]),
        "country": site.get("country") or "country unknown",
        "site_type": site.get("site_type") or "type unknown",
        "lat": site["lat"],
        "lon": site["lon"],
    }


@dataclass(frozen=True)
class CheckQuestion:
    batch_id: str
    site_id: str
    name: str
    country: str
    site_type: str
    lat: float
    lon: float
    qid: str | None
    served: Mapping[str, Any]
    source: str
    image: str
    jpeg_sha256: str
    #: A thumbnail shown through its file's rendering: `{"render_url", "stored_url", "error"}`.
    repair: Mapping[str, str] | None = None
    #: A recheck's context (`recheck.CONTEXT_KEYS`); None for the first check, whose prompt is
    #: byte for byte the one of 2026-09-30.
    context: Mapping[str, Any] | None = None
    #: The version of the re-check this question asks (a key of `RECHECK_PROMPTS`), recorded with
    #: it; None for the first check, and for a re-check recorded before the questions named their
    #: version (`RECHECK_PROMPT_UNNAMED`).
    recheck_prompt_id: str | None = None

    @property
    def prompt_id(self) -> str:
        if self.context is None:
            return CHECK_PROMPT_ID
        return self.recheck_prompt_id or RECHECK_PROMPT_UNNAMED

    def prompt(self) -> str:
        if self.context is not None:
            ctx = self.context
            if self.prompt_id not in RECHECK_PROMPTS:
                raise ST.StateError(
                    f"{self.batch_id}/{self.site_id}: the question asks {self.prompt_id!r}, a "
                    f"re-check version this code does not hold ({sorted(RECHECK_PROMPTS)})"
                )
            return RECHECK_PROMPTS[self.prompt_id].format(
                name=self.name,
                site_type=self.site_type,
                country=self.country,
                lat=self.lat,
                lon=self.lon,
                qid=_qid_line(self.qid),
                image=self.image,
                source=self.source,
                earlier_stage=ctx["earlier_stage"],
                earlier_answered_by=ctx["earlier_answered_by"],
                earlier_verdict=ctx["earlier_verdict"],
                earlier_shows=ctx["earlier_shows"],
                owner_link=_or_none(ctx["owner_link_file"] or ctx["owner_link_url"]),
                wikipedia=_or_none(ctx["wikipedia_title"]),
                cache=_or_none(ctx["wikipedia_cache_file"]),
                lead=_or_none(ctx["wikipedia_lead_image"]),
                description=_or_none(ctx["description"]),
            )
        return CHECK_PROMPT.format(
            name=self.name,
            site_type=self.site_type,
            country=self.country,
            lat=self.lat,
            lon=self.lon,
            qid=_qid_line(self.qid),
            image=self.image,
            source=self.source,
        )

    def as_json(self) -> dict[str, Any]:
        out = asdict(self)
        out["served"] = dict(self.served)
        out["repair"] = None if self.repair is None else dict(self.repair)
        out["context"] = None if self.context is None else dict(self.context)
        return out


@dataclass(frozen=True)
class Candidate:
    label: str
    kind: str
    image_id: int | None
    file: str | None
    why: str
    #: A `W` candidate's Commons rendering - the bytes shown, and what the thumbnail becomes when it
    #: is picked; None for a gallery row, whose local file is served.
    url: str | None
    image: str
    jpeg_sha256: str

    def line(self) -> str:
        named = f'Commons file "{self.file}"' if self.file else "no Commons file"
        return f"{self.label}: {self.image} - {self.why}; {named}"


@dataclass(frozen=True)
class ReplaceQuestion:
    batch_id: str
    site_id: str
    name: str
    country: str
    site_type: str
    lat: float
    lon: float
    qid: str | None
    served: Mapping[str, Any]
    verdict: str | None = None
    shows: str | None = None
    candidates: tuple[Candidate, ...] = ()
    #: The site served no image, so there is no check verdict to report: the question asks about
    #: the files its own Wikidata item claims, and there is no gallery to pick from.
    no_served: bool = False
    #: The version this question asks (a key of `REPLACE_PROMPTS`), recorded with it; None for one
    #: recorded before the questions named their version (`REPLACE_PROMPT_UNNAMED`).
    replace_prompt_id: str | None = None

    @property
    def prompt_id(self) -> str:
        return self.replace_prompt_id or REPLACE_PROMPT_UNNAMED

    def prompt(self) -> str:
        if self.prompt_id not in REPLACE_PROMPTS:
            raise ST.StateError(
                f"{self.batch_id}/{self.site_id}: the question asks {self.prompt_id!r}, a "
                f"replacement version this code does not hold ({sorted(REPLACE_PROMPTS)})"
            )
        if self.no_served:
            opening = (
                f'The archaeological site "{self.name}" ({self.site_type}, {self.country}; latitude '
                f"{self.lat}, longitude {self.lon}) serves no image at all. Its own Wikidata item "
                "claims one; these are the files that claim offers:"
            )
            gallery_rule = (
                "This site has no picture of its own, so every candidate is a W file: pick a W "
                "candidate you called depicts, or null."
            )
        else:
            opening = (
                f'The main image of the archaeological site "{self.name}" ({self.site_type}, '
                f"{self.country}; latitude {self.lat}, longitude {self.lon}) was judged not to show "
                f"the site: {self.verdict} - {self.shows}"
            )
            gallery_rule = (
                "If any G candidate depicts the site, pick a G candidate: only the gallery's "
                "pictures can become the page's image. Pick a W candidate only when no G candidate "
                "depicts the site."
            )
        return REPLACE_PROMPTS[self.prompt_id].format(
            opening=opening,
            gallery_rule=gallery_rule,
            qid=_qid_line(self.qid),
            candidates="\n".join(c.line() for c in self.candidates),
            labels=", ".join(f'"{c.label}": "..."' for c in self.candidates),
        )

    def labels(self) -> dict[str, Candidate]:
        return {c.label: c for c in self.candidates}

    def as_json(self) -> dict[str, Any]:
        out = asdict(self)
        out["served"] = dict(self.served)
        out["candidates"] = [asdict(c) for c in self.candidates]
        return out

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> ReplaceQuestion:
        fields = dict(data)
        fields["candidates"] = tuple(Candidate(**c) for c in data["candidates"])
        return cls(**fields)


def _or_none(value: Any) -> str:
    return str(value) if value else "none"


def _qid_line(qid: str | None) -> str:
    return f"{qid} (https://www.wikidata.org/wiki/{qid})" if qid else "none"


# ------------------------------------------------------------------------------ the answers
def _text(value: Any, key: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise AnswerError(f"'{key}' must be a non-empty string of at most {MAX_TEXT} characters")
    return value.strip()


#: The Commons page a recheck's `other_site` must cite (D15: "a Commons category or file-page check
#: by the agent"), and the fewest words its `shows` may name the monument in.
COMMONS_HOST = "commons.wikimedia.org"
MIN_SHOWS_WORDS = 3


def parse_check(
    text: str, question: CheckQuestion | None = None, *, strict: bool = False
) -> dict[str, str]:
    """One check answer. For a recheck question (`question.context`), or when `strict` is asked for
    (the hero re-check of the candidate search has no served question), an `other_site` verdict must
    also name what the picture shows (`MIN_SHOWS_WORDS` words) and cite a Commons page."""
    data = pilot.extract_json(text)
    if data is None:
        raise AnswerError("no JSON object in the answer")
    if set(data) != {"verdict", "shows", "basis"}:
        raise AnswerError(f"the answer carries {sorted(data)}, not ['basis', 'shows', 'verdict']")
    if data["verdict"] not in VERDICTS:
        raise AnswerError(f"'verdict' {data['verdict']!r} is not one of {list(VERDICTS)}")
    parsed = {
        "verdict": data["verdict"],
        "shows": _text(data["shows"], "shows"),
        "basis": _text(data["basis"], "basis"),
    }
    asks_more = strict or (question is not None and question.context is not None)
    if asks_more and parsed["verdict"] == OTHER_SITE:
        if len(parsed["shows"].split()) < MIN_SHOWS_WORDS:
            raise AnswerError(
                f"an other_site verdict names what the picture shows in at least "
                f"{MIN_SHOWS_WORDS} words, not {parsed['shows']!r}"
            )
        if COMMONS_HOST not in parsed["basis"]:
            raise AnswerError(
                f"an other_site verdict rests on the picture's Commons page: 'basis' must cite "
                f"{COMMONS_HOST}/..."
            )
    return parsed


def parse_replace(text: str, question: ReplaceQuestion) -> dict[str, Any]:
    data = pilot.extract_json(text)
    if data is None:
        raise AnswerError("no JSON object in the answer")
    if set(data) != {"candidates", "pick", "basis"}:
        raise AnswerError(f"the answer carries {sorted(data)}, not ['basis', 'candidates', 'pick']")
    labels = question.labels()
    given = data["candidates"]
    if not isinstance(given, dict) or set(given) != set(labels):
        raise AnswerError(f"'candidates' must give a verdict for exactly {sorted(labels)}")
    for label, verdict in given.items():
        if verdict not in VERDICTS:
            raise AnswerError(f"candidate {label}: {verdict!r} is not one of {list(VERDICTS)}")
    depicting = {label for label, verdict in given.items() if verdict == DEPICTS}
    gallery = {label for label in depicting if labels[label].kind == GALLERY_CANDIDATE}
    pick = data["pick"]
    if pick is None:
        if depicting:
            raise AnswerError(f"pick is null, but {sorted(depicting)} depict the site")
    elif pick not in depicting:
        raise AnswerError(f"pick {pick!r} is not a candidate you called depicts")
    elif gallery and pick not in gallery:
        raise AnswerError(
            f"pick {pick!r} is a W candidate, but G candidates {sorted(gallery)} depict"
        )
    return {"candidates": dict(given), "pick": pick, "basis": _text(data["basis"], "basis")}


# ------------------------------------------------------------------------------ files
def verify_precheck(run: Path) -> None:
    """The run's PRECHECK.jsonl is the one a stage was exported from.

    A stage pins it in its own export record, and every later stage refuses a run whose
    PRECHECK.jsonl is not that one. A claim-only run has no check stage, so its replace export
    pins it. The first export of a run has nothing to compare against - its record is written
    from the file itself, so the pin starts there.
    """
    pinned = next((name for name in (EXPORT_CHECK, EXPORT_REPLACE) if (run / name).exists()), None)
    if pinned is None:
        return
    record = json.loads((run / pinned).read_text(encoding="utf-8"))
    if ST.file_sha256(run / PC.PRECHECK_FILE) != record["precheck_sha256"]:
        raise ST.StateError(
            f"{run / PC.PRECHECK_FILE} is not the pre-check a stage was exported from "
            f"({pinned}) - the lane runs again in a new run directory"
        )


# ------------------------------------------------------------------------------ export: check
def _named_sites(sites: Sequence[str], prechecks: Mapping[str, Mapping[str, Any]]) -> set[str]:
    """The sites a `--sites` list names: each once, each pre-checked."""
    named = list(sites)
    if not named:
        raise ST.StateError("--sites names no site")
    if len(set(named)) != len(named):
        raise ST.StateError("--sites names a site twice")
    unknown = [sid for sid in named if sid not in prechecks]
    if unknown:
        raise ST.StateError(
            f"{len(unknown)} named site(s) are not in the pre-check (first {unknown[0]}): "
            "the pre-check must cover them"
        )
    return set(named)


def population_role(population: str) -> str | None:
    """The role a population's agents must answer in: `RECHECK_ROLE` for a recheck, else none (the
    lane's other populations take any role the operator names, or none)."""
    return RECHECK_ROLE if population in RECHECKS else None


def bound_role(run: Path, stage: str, role: str | None) -> str | None:
    """The role the run's `stage` is answered in: the population's (`population_role`) when it has
    one - a `role` the operator names that differs is refused - else the operator's."""
    if role is not None:
        RO.role(role)  # an unknown role is refused as such
    population = check_population(run)
    bound = population_role(population)
    if bound is not None and role is not None and role != bound:
        raise ST.StateError(
            f"the {stage} stage of a {population} run is answered in the role {bound}, not {role}"
        )
    return bound if bound is not None else role


def role_problems(rows: Sequence[Mapping[str, Any]], role: str) -> list[str]:
    """Why imported answers are not the role's: every answer a model gave (a mechanical row has no
    model) must be recorded `<role>:<agent>` and carry the role's registered model's stamp."""
    problems = []
    for row in rows:
        if row["model"] is None:
            continue
        who = f"{row['site_id']} (answered by {row['answered_by']!r})"
        if RO.role_of(row["answered_by"]) != role:
            problems.append(f"{who}: not in the role {role}")
            continue
        wrong = RO.answer_problem(row["answered_by"], row["model"], answered_at=row["answered_at"])
        if wrong is not None:
            problems.append(f"{who}: {wrong}")
    return problems


def needs_replacement(check: Mapping[str, Any], population: str) -> bool:
    """Whether a checked image goes on to the replacement stage: it was not called `depicts` - and,
    in a recheck, was not called `region_or_type` either (D15: the owner's hero stays). A picture
    of the site review goes on when both verdicts are against it (`review_result`)."""
    if population == RECHECK:
        return check["verdict"] not in (DEPICTS, REGION_OR_TYPE)
    if population == REVIEW:
        return review_result(check) == DENIED
    return check["verdict"] != DEPICTS


def review_result(check: Mapping[str, Any]) -> str:
    """What the review's verdict and this check's come to for one served picture.

    A view of the region or an example of the type stays when it is the owner's own link. Otherwise
    the picture is denied only when both say it is not this site: one the review could only call
    unclear has a single verdict against it and waits for another check (`review.unsettled`).
    An address that answers without a picture (HTTP 404) needs no second verdict - there is nothing
    to keep. One that could not be reached may be back in an hour: it is gone when the check of the
    next run cannot reach it either."""
    verdict, first = check["verdict"], check["first_verdict"]
    if verdict == DEPICTS:
        return SHOWS_SITE
    if verdict == UNFETCHABLE:
        return UNSETTLED if check["unreachable"] and first != UNFETCHABLE else DENIED
    if verdict == REGION_OR_TYPE and check["owner_linked"]:
        return OWNER_KEPT
    return UNSETTLED if first in (UNCLEAR, UNFETCHABLE) else DENIED


def candidate_verdict(first: str, second: str) -> str:
    """What two independent answers say of one candidate: the verdict both give; `region_or_type`,
    the weaker one, when both are against it for different reasons; `UNSETTLED` when one says it
    depicts the site and the other does not."""
    if first == second:
        return first
    return UNSETTLED if DEPICTS in (first, second) else REGION_OR_TYPE


def needs_confirmation(rep: Mapping[str, Any]) -> bool:
    """Whether a replacement answer can move or remove a picture beside the served one: it picked
    one, or it judged a row of the gallery."""
    kinds = {c["kind"] for c in rep["candidates_shown"]}
    return rep["pick"] is not None or GALLERY_CANDIDATE in kinds


def is_owner_link(served: Mapping[str, Any], context: Mapping[str, Any]) -> bool:
    """Whether a picture (its `file` and `url`) is the one the owner linked by hand in 2025: the
    same Commons file, or the same address of a picture that is no Commons file."""
    file, url = context["owner_link_file"], context["owner_link_url"]
    return (file is not None and served["file"] == file) or (bool(url) and served["url"] == url)


def file_behind(
    pictures: Pictures, served: Mapping[str, Any], stored_url: str, error: Unfetchable
) -> tuple[dict[str, str], bytes] | None:
    """A served thumbnail whose address serves no picture: the Commons file it names, when Commons
    still holds it as a still picture - its rendering's URL (the repair) and the rendering's bytes
    - else None (no picture). A rendering Commons names but does not serve stops the export, like
    every other missing file."""
    if served["file"] is None:
        return None
    info = pictures.commons.imageinfo([served["file"]])[served["file"]]
    render = picture_url(info)
    if render is None:
        return None
    data = pictures.url(render)
    return {"render_url": render, "stored_url": stored_url, "error": str(error)}, data


def export_check(
    run: Path,
    handoff: Path,
    state: ST.State,
    prechecks: Mapping[str, Mapping[str, Any]],
    pictures: Pictures,
    *,
    population: str = ALL,
    per_batch: int = CHECK_PER_BATCH,
    sites: Sequence[str] | None = None,
    context: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Every served image of the population into `handoff`, `per_batch` per batch.

    `sites` restricts the population to the sites named (each must be a pre-checked site that
    serves an image) and is recorded in `EXPORT_CHECK.json`, so the plan examines those sites and
    no others. The `recheck` population (D15) and the `review` one need `sites` and the `context` of
    every one of them (`recheck.build_context`), and ask the richer prompt (`RECHECK_PROMPT_ID`:
    `CHECK_PROMPT_V4`, D127), which every question records; the other populations take no context."""
    if population not in POPULATIONS:
        raise ST.StateError(f"population {population!r} is not one of {list(POPULATIONS)}")
    if not 1 <= per_batch <= CHECK_PER_BATCH:
        raise ST.StateError(f"a check batch holds 1..{CHECK_PER_BATCH} images, not {per_batch}")
    if (population in RECHECKS) != (context is not None):
        raise ST.StateError("a recheck needs its context, and no other population takes one")
    if population in RECHECKS and sites is None:
        raise ST.StateError("a recheck examines the sites it is given: --sites is required")
    if sites is not None:
        named = _named_sites(sites, prechecks)
    asked = [
        sid
        for sid in state.site_ids()
        if sid in prechecks
        and prechecks[sid]["status"] != PC.NO_IMAGE
        and (sites is None or sid in named)
        and (population != UNCONFIRMED_ONLY or prechecks[sid]["status"] == PC.UNCONFIRMED)
    ]
    if sites is not None and len(asked) != len(named):
        gone = sorted(named - set(asked))
        raise ST.StateError(
            f"{len(gone)} named site(s) serve no image or are not in the read (first {gone[0]})"
        )
    if context is not None:
        absent = [sid for sid in asked if sid not in context]
        if absent:
            raise ST.StateError(f"{len(absent)} site(s) have no context (first {absent[0]})")
    questions: list[CheckQuestion] = []
    unfetchable: list[dict[str, Any]] = []
    for sid in asked:
        n = len(questions)
        site, check = state.sites[sid], prechecks[sid]
        served = check["served"]
        repair: dict[str, str] | None = None
        if served["image_id"] is not None:
            row = next(r for r in state.rows[sid] if int(r["id"]) == served["image_id"])
            data = pictures.gallery(sid, row)
            source = str(row.get("commons_page_url") or row.get("original_url") or served["url"])
        else:
            # a thumbnail: its address, or - a local file no row of the site names - the file as
            # production serves it
            local = served["url"].startswith("/data/")
            source = PRODUCTION_ORIGIN + served["url"] if local else served["url"]
            try:
                data = pictures.url(source)
            except Unfetchable as exc:
                behind = file_behind(pictures, served, source, exc)
                if behind is None:
                    gone = {"site_id": sid, "url": source, "error": str(exc)}
                    if context is not None:
                        gone |= {
                            "unreachable": isinstance(exc, Unreachable),
                            "context": dict(context[sid]),
                        }
                    unfetchable.append(gone)
                    continue
                repair, data = behind
                source = repair["render_url"]
        image, digest = _image_ref(f"check-{sid}", data)
        question = CheckQuestion(
            batch_id=f"check-{n // per_batch + 1:03d}",
            **_site_fields(site),
            qid=check["qid"],
            served=served,
            source=source,
            image=image,
            jpeg_sha256=digest,
            repair=repair,
            context=None if context is None else dict(context[sid]),
            recheck_prompt_id=None if context is None else RECHECK_PROMPT_ID,
        )
        OH.export(
            handoff,
            batch_id=question.batch_id,
            stage=STAGE_CHECK,
            label=sid,
            field="served_image",
            prompt=question.prompt(),
            image_name=f"check-{sid}",
            image=data,
        )
        questions.append(question)
    digest = ST.write_text_once(
        run / QUESTIONS_CHECK, ST.jsonl_text(q.as_json() for q in questions)
    )
    batches: dict[str, list[str]] = {}
    for q in questions:
        batches.setdefault(q.batch_id, []).append(q.site_id)
    summary = {
        "handoff": str(handoff),
        "population": population,
        "role": population_role(population),
        "prompt_id": RECHECK_PROMPT_ID if context is not None else CHECK_PROMPT_ID,
        "sites": None if sites is None else list(sites),
        "questions": len(questions),
        "questions_sha256": digest,
        "read_sha256": state.sha256,
        "precheck_sha256": ST.file_sha256(run / PC.PRECHECK_FILE),
        "unfetchable": unfetchable,
        "batches": batches,
    }
    ST.write_text_once(run / EXPORT_CHECK, ST.json_text(summary))
    return {k: v for k, v in summary.items() if k not in ("batches", "unfetchable")} | {
        "batches": len(batches),
        "unfetchable": len(unfetchable),
    }


# ------------------------------------------------------------------------------ export: replace
def wanted_files(
    precheck: Mapping[str, Any], harvest: PC.Harvest, commons: Commons
) -> list[tuple[str, str]]:
    """The files the site's own Wikidata item claims: its image (P18) and the files of its Commons
    categories (P373), each with the reason it was wanted.

    One reader for three callers: `candidates_for` offers them to a site whose served image
    failed, `export_replace` asks about them for a site that serves **no** image - which the check
    stage never sees, so without this its item's files would never be looked at - and
    `no_image_report` reads it to tell a claim that names a file from one whose category names
    none.
    """
    qid = precheck["qid"]
    if not qid:
        return []
    entity = harvest.entity(qid)
    wanted: list[tuple[str, str]] = []
    for name in PC.p18_files(entity):
        wanted.append((name, "the site's Wikidata image (P18)"))
    for category in PC.p373_categories(entity):
        for name in commons.members(category, MEMBERS_CAP):
            wanted.append((name, f'in the site\'s Commons category "{category}" (P373)'))
    return wanted


def candidates_for(
    state: ST.State,
    precheck: Mapping[str, Any],
    harvest: PC.Harvest,
    commons: Commons,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The candidates of one site, in label order, and the Wikidata files that cannot be shown.

    G: every live row but the failed served one, in the order the page would serve them.
    W: the item's P18 files, then the first `MEMBERS_CAP` files of its P373 categories, that are
    neither a gallery row's file nor the failed served file - each once, in that order, and each a
    still picture with its rendering (`picture_url`). A file Commons does not hold (`missing`) or
    that is no still picture (`NOT_A_PICTURE`, its MIME type as `detail`) is `unavailable`.
    """
    sid = str(precheck["site_id"])
    served = precheck["served"]
    rows = ST.live_rows(state.rows.get(sid, ()))
    gallery = [r for r in rows if int(r["id"]) != served.get("image_id")]
    # a file the gallery holds - live or excluded - is no new candidate: an excluded row was judged
    # (or removed) before, and unhiding it needs a judgement of its own (WD2, D15)
    known = {ST.file_of_row(r) for r in state.rows.get(sid, ())} | {served.get("file")}
    known.discard(None)
    seen: set[str] = set()
    files: list[tuple[str, str]] = []
    for name, why in wanted_files(precheck, harvest, commons):
        if name not in known and name not in seen:
            seen.add(name)
            files.append((name, why))
    info = commons.imageinfo(name for name, _ in files)
    out: list[dict[str, Any]] = [
        {"kind": GALLERY_CANDIDATE, "row": r, "why": "from the site's gallery"} for r in gallery
    ]
    unavailable: list[dict[str, Any]] = []
    for name, why in files:
        if info[name]["status"] != OK:
            unavailable.append(
                {"file": name, "why": why, "status": info[name]["status"], "detail": ""}
            )
            continue
        shown = picture_url(info[name])
        if shown is None:
            detail = str(info[name].get("mime"))
            unavailable.append(
                {"file": name, "why": why, "status": NOT_A_PICTURE, "detail": detail}
            )
            continue
        out.append({"kind": COMMONS_CANDIDATE, "file": name, "why": why, "picture_url": shown})
    return out, unavailable


def export_replace(
    run: Path,
    handoff: Path,
    state: ST.State,
    prechecks: Mapping[str, Mapping[str, Any]],
    harvest: PC.Harvest,
    pictures: Pictures,
    *,
    images_per_batch: int = REPLACE_IMAGES_PER_BATCH,
    claimed_only: bool = False,
    sites: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Every served image the check did not call `depicts`, with its candidates - and every site
    that serves **no** image while its own Wikidata item claims one, with that claim's files: the
    check stage never sees a site without a served image, so this is the only place its claim can
    be examined. A `W` rendering Commons does not serve is `unavailable` (`UNFETCHABLE`); a gallery
    file that cannot be read stops the export, as in the check stage.

    `claimed_only` exports just the claim population, for a run that does not re-judge the served
    images (the 2026-09-30 run already judged and delivered them). It is refused while a judged
    image failed, and the record then carries no `check_sha256`, so the plan can never read it as a
    full replace export."""
    verify_precheck(run)
    if claimed_only and (run / CHECK).exists():
        # A claim-only export names no failed image, so the plan would hold every served image as
        # judged and clear nothing - the sites the check rejected would be planned as "no image".
        failed = [c for c in read_jsonl(run / CHECK) if c["verdict"] != DEPICTS]
        if failed:
            raise ST.StateError(
                f"{len(failed)} served image(s) were judged and did not show their site: this run "
                "must export the failed images too, not the claimed files alone"
            )
    checks = [] if claimed_only else read_jsonl(run / CHECK)
    population = check_population(run)
    if sites is not None:
        named = _named_sites(sites, prechecks)
        recorded = _check_sites(run)
        if recorded is not None and named != set(recorded):
            raise ST.StateError("--sites is not the list the check stage was exported for")
    failed = [c for c in checks if needs_replacement(c, population)]
    claimed = [
        sid
        for sid, pre in prechecks.items()
        if pre["status"] == PC.NO_IMAGE
        and (sites is None or sid in named)
        and wanted_files(pre, harvest, pictures.commons)
    ]
    asked: list[tuple[str, Mapping[str, Any] | None]] = [(str(c["site_id"]), c) for c in failed]
    asked += [(sid, None) for sid in claimed]
    questions: list[ReplaceQuestion] = []
    without: list[dict[str, Any]] = []
    not_shown: dict[str, list[dict[str, Any]]] = {}
    batch, in_batch = 1, 0
    for sid, check in asked:
        precheck = prechecks[sid]
        found, unavailable = candidates_for(state, precheck, harvest, pictures.commons)
        shown: list[tuple[dict[str, Any], bytes]] = []
        for c in found:
            if c["kind"] == GALLERY_CANDIDATE:
                shown.append((c, pictures.gallery(sid, c["row"])))
                continue
            try:
                shown.append((c, pictures.url(c["picture_url"])))
            except Unfetchable as exc:
                gone = {"file": c["file"], "why": c["why"], "status": UNFETCHABLE}
                unavailable.append(gone | {"detail": str(exc)})
        if unavailable:
            not_shown[sid] = unavailable
        if not shown:
            without.append({"site_id": sid, "unavailable": unavailable})
            continue
        if in_batch and in_batch + len(shown) > images_per_batch:
            batch, in_batch = batch + 1, 0
        in_batch += len(shown)
        candidates: list[Candidate] = []
        g = w = 0
        for c, data in shown:
            if c["kind"] == GALLERY_CANDIDATE:
                g += 1
                row = c["row"]
                label, name = f"G{g}", f"replace-g-{int(row['id'])}"
                image_id, file, url = int(row["id"]), ST.file_of_row(row), None
            else:
                w += 1
                label = f"W{w}"
                name = "replace-w-" + hashlib.sha256(c["file"].encode("utf-8")).hexdigest()[:24]
                image_id, file, url = None, c["file"], c["picture_url"]
            image, digest = write_image(handoff, name, data)
            candidates.append(
                Candidate(label, c["kind"], image_id, file, c["why"], url, image, digest)
            )
        site = state.sites[sid]
        question = ReplaceQuestion(
            batch_id=f"replace-{batch:03d}",
            **_site_fields(site),
            qid=precheck["qid"],
            served=precheck["served"],
            verdict=check["verdict"] if check is not None else None,
            shows=check["shows"] if check is not None else None,
            candidates=tuple(candidates),
            no_served=check is None,
            replace_prompt_id=REPLACE_PROMPT_ID,
        )
        OH.export(
            handoff,
            batch_id=question.batch_id,
            stage=STAGE_REPLACE,
            label=sid,
            field="claimed_file" if check is None else "served_image",
            prompt=question.prompt(),
        )
        questions.append(question)
    digest = ST.write_text_once(
        run / QUESTIONS_REPLACE, ST.jsonl_text(q.as_json() for q in questions)
    )
    batches: dict[str, list[str]] = {}
    for q in questions:
        batches.setdefault(q.batch_id, []).append(q.site_id)
    summary = {
        "handoff": str(handoff),
        "prompt_id": REPLACE_PROMPT_ID,
        "role": population_role(population),
        "claimed_only": claimed_only,
        "sites": None if sites is None else list(sites),
        "failed": len(failed),
        "claimed": len(claimed),
        "questions": len(questions),
        "questions_sha256": digest,
        "check_sha256": None if claimed_only else ST.file_sha256(run / CHECK),
        "precheck_sha256": ST.file_sha256(run / PC.PRECHECK_FILE),
        #: Every site that serves no image while its item claims a file: the plan refuses to run
        # while one of them is unanswered, and a report of the no-image remainder reads this list.
        "claimed_sites": claimed,
        "without_candidates": without,
        "unavailable": not_shown,
        "batches": batches,
    }
    ST.write_text_once(run / EXPORT_REPLACE, ST.json_text(summary))
    return {
        "failed": len(failed),
        "claimed": len(claimed),
        "questions": len(questions),
        "without_candidates": len(without),
        "batches": len(batches),
    }


def export_confirm(run: Path, handoff: Path) -> dict[str, Any]:
    """The replacement questions of a review run once more, for a second agent per site.

    Asked is every question whose first answer can move or remove a picture (`needs_confirmation`):
    the same prompt and the same pictures, under batch ids of their own (`confirm-NNN`), so the two
    answers can be told apart. Nothing of the first answer is shown."""
    population = check_population(run)
    if population != REVIEW:
        raise ST.StateError(f"a {population} run has no {STAGE_CONFIRM} stage")
    verify_precheck(run)
    shown = Path(json.loads((run / EXPORT_REPLACE).read_text(encoding="utf-8"))["handoff"])
    answers = {row["site_id"]: row for row in read_jsonl(run / REPLACE)}
    if handoff.resolve() == shown.resolve():
        raise ST.StateError(f"{handoff} holds the first answers: the second agent needs its own")
    questions: list[ReplaceQuestion] = []
    batches: dict[str, list[str]] = {}
    for first in _questions(run, STAGE_REPLACE).values():
        if not needs_confirmation(answers[first.site_id]):
            continue
        batch_id = first.batch_id.replace("replace-", "confirm-")
        question = replace(first, batch_id=batch_id)
        for c in question.candidates:
            write_once(handoff / c.image, (shown / c.image).read_bytes(), source=str(shown))
        OH.export(
            handoff,
            batch_id=batch_id,
            stage=STAGE_CONFIRM,
            label=question.site_id,
            field="served_image",
            prompt=question.prompt(),
        )
        questions.append(question)
        batches.setdefault(batch_id, []).append(question.site_id)
    digest = ST.write_text_once(
        run / QUESTIONS_CONFIRM, ST.jsonl_text(q.as_json() for q in questions)
    )
    summary = {
        "handoff": str(handoff),
        "prompt_id": REPLACE_PROMPT_ID,
        "role": population_role(population),
        "questions": len(questions),
        "questions_sha256": digest,
        "replace_sha256": ST.file_sha256(run / REPLACE),
        "batches": batches,
    }
    ST.write_text_once(run / EXPORT_CONFIRM, ST.json_text(summary))
    return {"questions": len(questions), "batches": len(batches)}


def check_population(run: Path) -> str:
    """The population the run's check stage was exported for (`ALL` when it has no check stage)."""
    path = run / EXPORT_CHECK
    return json.loads(path.read_text(encoding="utf-8"))["population"] if path.exists() else ALL


def _check_sites(run: Path) -> list[str] | None:
    """The sites the run's check stage was restricted to, or None for an unrestricted stage (or a
    run that has none)."""
    path = run / EXPORT_CHECK
    return json.loads(path.read_text(encoding="utf-8")).get("sites") if path.exists() else None


def run_sites(run: Path) -> list[str] | None:
    """The sites the run examines, as its export records say: the check stage's list, else the
    replacement stage's, else None (every pre-checked site). The two lists must agree."""
    lists = {}
    for name in (EXPORT_CHECK, EXPORT_REPLACE):
        path = run / name
        if path.exists():
            lists[name] = json.loads(path.read_text(encoding="utf-8")).get("sites")
    named = [sites for sites in lists.values() if sites is not None]
    if len({tuple(sorted(sites)) for sites in named}) > 1:
        raise ST.StateError("the check and the replacement export name different sites")
    return named[0] if named else None


# ------------------------------------------------------------------------------ the agent's aids
def _questions(run: Path, stage: str) -> dict[tuple[str, str], Any]:
    rows = read_jsonl(run / STAGE_FILES[stage][0])
    if stage == STAGE_CHECK:
        return {(r["batch_id"], r["site_id"]): CheckQuestion(**r) for r in rows}
    return {(r["batch_id"], r["site_id"]): ReplaceQuestion.from_json(r) for r in rows}


def stage_of(run: Path, handoff: Path) -> str:
    """Which stage's handoff this is, by the export record that names it."""
    for stage, (_, name, _) in STAGE_FILES.items():
        path = run / name
        if path.is_file():
            record = json.loads(path.read_text(encoding="utf-8"))
            if Path(record["handoff"]).resolve() == handoff.resolve():
                return stage
    raise ST.StateError(f"{handoff} is the handoff of no export of {run}")


def parse(stage: str, question: Any, text: str) -> dict[str, Any]:
    return parse_check(text, question) if stage == STAGE_CHECK else parse_replace(text, question)


def check_answer(run: Path, handoff: Path, batch_id: str, label: str, text: str) -> str | None:
    """The shape problem of one answer text, or None. Nothing is recorded."""
    stage = stage_of(run, handoff)
    question = _questions(run, stage).get((batch_id, label))
    if question is None:
        raise ST.StateError(f"{batch_id}/{label} is no question of {handoff}")
    try:
        parse(stage, question, text)
    except AnswerError as exc:
        return str(exc)
    return None


#: The model the answering agents of this lane run as when a brief names no role: the model the
#: latest owner move without calibration put every role on (`roles.ROLELESS_MODEL`: Opus 5.6 since
#: D159, Opus 5.5 under D157, Fable 5.2 under D153, Sonnet 5.5 before - the `image_depicts` role of
#: D6). It must be one of `opus_handoff.NEW_ANSWER_MODELS`, or the recording command of the brief
#: would be refused.
#: The answers of 2026-09-30 keep their Sonnet stamp and the MiniMax ones of 2026-10-03 to
#: 2026-10-07 stay valid for reading.
ANSWER_MODEL = RO.ROLELESS_MODEL
#: The population of a claim-only run: the sites that serve nothing while their Wikidata item
#: claims a file. The sites that serve an image were judged by the 2026-09-30 run and delivered;
#: this plan may not touch them, and says so instead of claiming them for its own.
CLAIMED_ONLY = "claimed-only"
BRIEF = (
    """You are agent {batch} of the served-image check ({what}), running as {answer_model}{as_role}. You answer {count} \
question(s), each about another archaeological site. Answer each one on its own.

Read ONLY your own files: {handoff}/{batch}/MANIFEST.jsonl lists your questions, one JSON line \
each with its "label" and its "prompt_path" (relative to {handoff}). Each prompt names its picture \
file(s) under {handoff}/images/ - open every picture with your Read tool, which shows it to you. \
Open no other file of the repository: no other batch, nothing else under output/ or docs/, no \
database (except a cached Wikipedia text a prompt names). Where a prompt allows it, research on the web; a prompt that names a cached Wikipedia text (a JSON file) lets you read that file first. """
    + WR.VERIFIER_RULE
    + """

For each question:
1. Read {handoff}/<prompt_path> and look at every picture it names.
2. Decide exactly as the prompt asks.
3. Write your answer - only the JSON object the prompt specifies - to a new UTF-8 file of your own:
   {scratch}/<label>.json
4. Check its shape (nothing is judged):
   ./.venv/Scripts/python.exe scripts/remediation/served_image/run.py check-answer --run-dir {run} \
--handoff {handoff} --batch-id {batch} --label <label> --text-file {scratch}/<label>.json
   It prints the problem, if any: fix the shape, never the finding.
5. Record it - an answer is written once:
   ./.venv/Scripts/python.exe scripts/remediation/opus_handoff.py answer --dir {handoff} \
--batch-id {batch} --stage {stage} --label <label> --answered-by {batch} \
--model <the model id you run as: {answer_model}>{role_flag} \
--text-file {scratch}/<label>.json

When every question of the batch is recorded, report how many answers you recorded.
"""
)


def _shown(path: Path) -> str:
    return path.resolve().as_posix()


def brief(run: Path, handoff: Path, batch_id: str, role: str | None = None) -> str:
    """The instruction of one batch's agent. With a `role` of the D6 registry (`roles.ROLES`) the
    agent runs as that role's model and records its answers `--role <role>`; without one the text is
    the lane's original, Sonnet 5.5 and no role (the answers of 2026-09-30 were given so). A recheck
    run is bound to `RECHECK_ROLE` (`bound_role`): its brief names that role whatever is asked."""
    stage = stage_of(run, handoff)
    role = bound_role(run, stage, role)
    answer_model = ANSWER_MODEL if role is None else RO.role(role).model
    labels = [label for batch, label in _questions(run, stage) if batch == batch_id]
    if not labels:
        raise ST.StateError(f"{batch_id} is no batch of {handoff}")
    shown = _shown(handoff)
    return BRIEF.format(
        batch=batch_id,
        what="does each main image show its site?"
        if stage == STAGE_CHECK
        else "which candidate must serve a site that needs one: a main image that does not show "
        "its site, or a site that serves no image at all",
        count=len(labels),
        handoff=shown,
        scratch=f"{shown}-scratch/{batch_id}",
        run=_shown(run),
        stage=stage,
        answer_model=answer_model,
        as_role="" if role is None else f" in the role {role} at effort {RO.role(role).effort}",
        role_flag="" if role is None else f" --role {role}",
    )


# ------------------------------------------------------------------------------ import
def _review_fields(served: Mapping[str, Any], context: Mapping[str, Any]) -> dict[str, Any]:
    """What a check row of a review run carries beside the answer: the first verdict and the owner's
    link, both as the question named them."""
    return {
        "first_verdict": context["earlier_verdict"],
        "owner_linked": is_owner_link(served, context),
        "owner_link_file": context["owner_link_file"],
        "owner_link_url": context["owner_link_url"],
    }


def import_stage(run: Path, stage: str, role: str | None = None) -> dict[str, Any]:
    """Every answer of the stage, validated, re-prompted and parsed, into its result file.

    With a `role` every answer must have been recorded in it (`answered_by` = `<role>:<agent>`) by
    the role's registered model; an answer that names another role or carries another model's stamp
    stops the import. Without one, an answer that names a role still has to carry that role's
    model's stamp (`roles.answer_problem`). A recheck run is bound to `RECHECK_ROLE`
    (`bound_role`): a `role` that differs is refused, and with none given the bound role applies."""
    role = bound_role(run, stage, role)
    questions_name, export_name, result_name = STAGE_FILES[stage]
    record_path = run / export_name
    if not record_path.is_file():
        raise ST.StateError(f"{record_path} does not exist - export the stage first")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    if stage != STAGE_CHECK and record["questions"] == 0:
        raise ST.StateError(
            f"{record_path.name}: the export asked nothing - there is nothing to import; `plan` "
            "goes on without it"
        )
    verify_precheck(run)
    handoff = Path(record["handoff"])
    questions_file = run / questions_name
    if ST.file_sha256(questions_file) != record["questions_sha256"]:
        raise ST.StateError(f"{questions_file} is not the file the export recorded")
    manifest: dict[tuple[str, str], dict[str, Any]] = {}
    if record["questions"]:  # the handoff exists from its first question on (`OH.export`)
        validation = OH.validate(handoff)
        if not validation.ok:
            raise ST.StateError(
                f"{handoff} does not validate: {len(validation.missing)} missing, "
                f"{len(validation.stale)} stale, {len(validation.malformed)} malformed, "
                f"{len(validation.orphans)} orphan answers - "
                f"`opus_handoff.py validate --dir {handoff}`"
            )
        manifest = {(m["batch_id"], m["label"]): m for m in OH.manifest(handoff)}
    out: list[dict[str, Any]] = []
    problems: list[str] = []
    for (batch_id, label), question in _questions(run, stage).items():
        line = manifest.get((batch_id, label))
        prompt = question.prompt()
        if line is None or line["prompt_sha256"] != OH.prompt_sha256(prompt):
            raise ST.StateError(f"{batch_id}/{label}: the manifest does not name this prompt")
        if stage == STAGE_CHECK:
            shown = handoff / question.image
            if hashlib.sha256(shown.read_bytes()).hexdigest() != question.jpeg_sha256:
                raise ST.StateError(f"{shown} is not the picture the question showed")
        else:
            for c in question.candidates:
                shown = handoff / c.image
                if hashlib.sha256(shown.read_bytes()).hexdigest() != c.jpeg_sha256:
                    raise ST.StateError(f"{shown} is not the picture candidate {c.label} showed")
        answer = OH.read_answer(handoff, batch_id=batch_id, stage=stage, label=label, prompt=prompt)
        problem = RO.answer_problem(
            answer.answered_by, answer.model, answered_at=answer.answered_at
        )
        if problem is not None:
            raise ST.StateError(f"{batch_id}/{label}: {problem}")
        if role is not None and RO.role_of(answer.answered_by) != role:
            raise ST.StateError(
                f"{batch_id}/{label}: answered by {answer.answered_by!r}, not in the role {role}"
            )
        try:
            parsed = parse(stage, question, answer.text)
        except AnswerError as exc:
            problems.append(f"{batch_id}/{label}: {exc}")
            continue
        base = {
            "site_id": label,
            "batch_id": batch_id,
            "prompt_id": question.prompt_id,
            "prompt_sha256": line["prompt_sha256"],
            "answered_by": answer.answered_by,
            "answered_at": answer.answered_at,
            "model": answer.model,
            "served": dict(question.served),
        }
        if stage == STAGE_CHECK:
            base["repair"] = None if question.repair is None else dict(question.repair)
            if record["population"] == REVIEW:
                base |= _review_fields(question.served, question.context)
        else:
            base["candidates_shown"] = [asdict(c) for c in question.candidates]
        out.append(base | parsed)
    if problems:
        raise ST.StateError(
            f"{len(problems)} answer(s) are not in shape - delete them and have them answered "
            "again: " + "; ".join(problems[:5])
        )
    if stage == STAGE_CHECK:
        served = {q.site_id: q.served for q in _questions(run, stage).values()}
        prechecks = PC.load_prechecks(run / PC.PRECHECK_FILE)
        for gone in record["unfetchable"]:
            served[gone["site_id"]] = prechecks[gone["site_id"]]["served"]
            out.append(
                {
                    "site_id": gone["site_id"],
                    "batch_id": None,
                    "prompt_id": None,
                    "prompt_sha256": None,
                    "answered_by": MECHANICAL,
                    "answered_at": None,
                    "model": None,
                    "served": dict(served[gone["site_id"]]),
                    "repair": None,
                    "verdict": UNFETCHABLE,
                    "shows": f"no picture: {gone['error']}",
                    "basis": f"{gone['url']} serves no picture ({gone['error']})",
                }
            )
            if record["population"] == REVIEW:
                out[-1] |= _review_fields(served[gone["site_id"]], gone["context"])
                out[-1]["unreachable"] = gone["unreachable"]
    digest = ST.write_text_once(run / result_name, ST.jsonl_text(out))
    counts: dict[str, int] = {}
    for row in out:
        key = row["verdict"] if stage == STAGE_CHECK else ("pick" if row["pick"] else "no pick")
        counts[key] = counts.get(key, 0) + 1
    return {"answers": len(out), "sha256": digest, "counts": counts}
