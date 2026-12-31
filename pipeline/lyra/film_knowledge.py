"""The checked facts behind our films: storing a delivery, the state, the proposals for a page.

`film_knowledge_rules.read_delivery` decides what a delivery is worth. This module writes it, tells
the film studio's dashboard how things stand and gives the readers (search index, Lyra, Theo) the
facts that stand. Nothing is deleted: a fact that no longer holds is withdrawn with its reason.

    python -m pipeline.lyra.film_knowledge notes [--all]
    python -m pipeline.lyra.film_knowledge decide ID accepted|declined|written --words "…"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select, text, tuple_
from sqlalchemy.orm import Session

from pipeline.database import (
    FilmFact,
    FilmKnowledge,
    FilmKnowledgeReceipt,
    FilmPageNote,
    UnifiedSite,
    get_session,
)
from pipeline.lyra.film_knowledge_rules import (
    Delivery,
    DeliveryRefused,
    Fact,
    PageNote,
    Refused,
    RefusedNote,
    Withdrawal,
    quoted_at,
)
from pipeline.sites_html_renderer import encode_path, site_path
from pipeline.utils.public_sites import curated_page

FilmState = Literal["approved", "public", "withdrawn"]
#: What the owner can say to a proposal. `open` and `gone` come from the deliveries alone.
DECISIONS = ("accepted", "declined", "written")
SITE_URL = "https://ancientnerds.com"

#: The columns a delivery sets on a fact. A difference in one of them is an update.
_FACT_FIELDS = (
    "statement",
    "contested",
    "proof",
    "claim",
    "quotes",
    "source",
    "urls",
    "as_of",
    "spoken_in",
)


def film_state(film: FilmKnowledge, now: datetime) -> FilmState:
    """The one place that says whether a film may be named to the public."""
    if film.withdrawn_reason is not None:
        return "withdrawn"
    if film.youtube_id and film.public_at and film.public_at <= now:
        return "public"
    return "approved"


# ─── Storing ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    country: str

    @property
    def url(self) -> str:
        return SITE_URL + encode_path(site_path(self.country, self.name, self.id))


def _lock(session: Session, film: str) -> None:
    """Two deliveries of one film at a time wait for each other here."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
        {"name": f"film-knowledge:{film}"},
    )


def _store_facts(session: Session, delivery: Delivery, now: datetime) -> Counter[str]:
    """New, changed, withdrawn and returned facts of one film. Counts what happened. A fact that no
    longer stands always carries the reason of today."""
    known = {
        row.fact_id: row
        for row in session.scalars(select(FilmFact).where(FilmFact.film == delivery.film))
    }
    counts: Counter[str] = Counter()
    for fact in delivery.facts:
        values = {name: getattr(fact, name) for name in _FACT_FIELDS}
        values["withdrawn_reason"] = None
        row = known.pop(fact.fact_id, None)
        if row is None:
            session.add(
                FilmFact(
                    film=delivery.film,
                    fact_id=fact.fact_id,
                    received_at=now,
                    changed_at=now,
                    **values,
                )
            )
            counts["new"] += 1
            continue
        changed = [name for name, value in values.items() if getattr(row, name) != value]
        if not changed:
            continue
        counts["updated"] += 1
        for name in changed:
            setattr(row, name, values[name])
        row.changed_at = now
    reasons = {item.fact_id: item.reason for item in [*delivery.left_out, *delivery.refused]}
    for fact_id, row in known.items():
        reason = reasons.get(fact_id, "its row is no longer in the ledger")
        if row.withdrawn_reason != reason:
            counts["withdrawn"] += row.withdrawn_reason is None
            row.withdrawn_reason, row.changed_at = reason, now
    return counts


def _notes_of(session: Session, film: str) -> dict[str, FilmPageNote]:
    query = select(FilmPageNote).where(FilmPageNote.film == film)
    return {row.note_key: row for row in session.scalars(query)}


#: The fields whose words a page note quotes. The others are values: a start, a type, a point.
_WORDED = ("description", "card", "name")


def _on_the_page(
    delivery: Delivery, page: dict[str, Any], decided: Collection[str]
) -> tuple[list[PageNote], list[RefusedNote]]:
    """The notes whose words the page has now, and the others with the reason. What the owner
    decided is no question any more, so his decision stays when the page has changed since."""
    notes, refused = [], list(delivery.refused_notes)
    for note in delivery.notes:
        words = " ".join(note.page_says.split())
        present = " ".join(str(page[note.field] or "").split()) if note.field in _WORDED else words
        if note.key in decided or words in present:
            notes.append(note)
        else:
            reason = "the page does not say these words (page_says)"
            refused.append(RefusedNote(note.field, note.note, reason))
    return notes, refused


def _store_notes(
    session: Session,
    film: str,
    notes: Sequence[PageNote],
    known: dict[str, FilmPageNote],
    now: datetime,
) -> int:
    """New proposals are open, open ones that a delivery no longer has are gone, and what the
    owner decided stays decided. Returns the number of proposals that are new or open again."""
    new = 0
    for note in {note.key: note for note in notes}.values():
        row = known.get(note.key)
        if row is None:
            session.add(
                FilmPageNote(
                    film=film,
                    note_key=note.key,
                    kind=note.kind,
                    field=note.field,
                    page_says=note.page_says,
                    fact_ids=note.fact_ids,
                    note=note.note,
                    proposal=note.proposal,
                    state="open",
                    created_at=now,
                )
            )
            new += 1
            continue
        if row.state == "gone":
            row.state = "open"
            new += 1
        if row.state == "open":
            row.kind, row.fact_ids, row.proposal = note.kind, note.fact_ids, note.proposal
    delivered = {note.key for note in notes}
    for key, row in known.items():
        if row.state == "open" and key not in delivered:
            row.state = "gone"
    return new


def _refused_json(refused: Sequence[Refused]) -> list[dict[str, str]]:
    return [{"id": item.fact_id, "reason": item.reason} for item in refused]


def _notes_json(refused: Sequence[RefusedNote]) -> list[dict[str, str]]:
    return [asdict(item) for item in refused]


def _fingerprint(*content: Any) -> str:
    text = json.dumps(content, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def store(session: Session, delivery: Delivery, now: datetime) -> dict[str, Any]:
    """Write one delivery and say what it changed. The caller commits, or rolls a dry run back.

    Raises DeliveryRefused when the film's site has no page of ours. Whether something changed is
    decided by what the delivery is worth under the rules of today and the page of today, not by
    its bytes: after a rule was corrected, the same delivery sent again brings the change in.
    """
    _lock(session, delivery.film)
    page = page_fields(session, delivery.site_prefix)
    if page is None:
        raise DeliveryRefused([f"no site page of ours ends in {delivery.site_prefix}"])
    site = Site(page["id"], page["name"], page["country"])
    known = _notes_of(session, delivery.film)
    decided = {key for key, row in known.items() if row.state in DECISIONS}
    notes, refused_notes = _on_the_page(delivery, page, decided)

    film = session.get(FilmKnowledge, delivery.film)
    content = _fingerprint(
        asdict(delivery), site.id, [asdict(note) for note in [*notes, *refused_notes]]
    )
    changed = film is None or film.content_sha256 != content or film.site_id != uuid.UUID(site.id)
    counts: Counter[str] = Counter()
    new_notes = 0
    receipt: FilmKnowledgeReceipt | None = None
    if changed:
        if film is None:
            film = FilmKnowledge(film=delivery.film, received_at=now)
            session.add(film)
        film.studio_film = delivery.studio_film or film.studio_film
        # Without a video the delivery says nothing about it. A film that is public stays named,
        # one that was only planned is not: its hour may have been called off.
        if delivery.youtube_id is not None:
            film.youtube_id, film.public_at = delivery.youtube_id, delivery.public_at
        elif film.public_at is not None and film.public_at > now:
            film.youtube_id = film.public_at = None
        film.title = delivery.title
        film.format = delivery.format
        film.language = delivery.language
        film.site_id = uuid.UUID(site.id)
        film.script_sha256 = delivery.script_sha256
        film.content_sha256 = content
        film.text_approved_on = delivery.text_approved_on
        film.approval_words = delivery.approval_words
        film.withdrawn_reason = None
        film.changed_at = now
        session.flush()
        counts = _store_facts(session, delivery, now)
        new_notes = _store_notes(session, delivery.film, notes, known, now)
        session.flush()
    facts = {
        "received": delivery.received,
        "stands": len(delivery.facts),
        "new": counts["new"],
        "updated": counts["updated"],
        "withdrawn": counts["withdrawn"],
        "refused": len(delivery.refused),
        "left_out": len(delivery.left_out),
    }
    refused_rows, refused_pages = _refused_json(delivery.refused), _notes_json(refused_notes)
    if changed:
        receipt = FilmKnowledgeReceipt(
            film=delivery.film,
            received_at=now,
            content_sha256=content,
            counts=facts,
            refused=refused_rows,
            refused_notes=refused_pages,
        )
        session.add(receipt)
        session.flush()
    open_notes = sum(row.state == "open" for row in _notes_of(session, delivery.film).values())
    return {
        "film": delivery.film,
        "changed": changed,
        "site": {"id": site.id, "name": site.name, "url": site.url},
        "facts": facts,
        "refused": refused_rows,
        "sources": _source_count(delivery.facts),
        "notes": {"open": open_notes, "new": new_notes, "refused": refused_pages},
        "receipt": receipt.id if receipt else None,
    }


def withdraw(session: Session, withdrawal: Withdrawal, now: datetime) -> dict[str, Any]:
    """The owner took his yes back: no fact of the film stands, and no proposal is open. The answer
    has the form of a delivery's, with the row counts of the last one."""
    _lock(session, withdrawal.film)
    film = session.get(FilmKnowledge, withdrawal.film)
    if film is None:
        raise DeliveryRefused([f"no film {withdrawal.film!r} is here to withdraw"])
    last = session.scalars(
        select(FilmKnowledgeReceipt)
        .where(FilmKnowledgeReceipt.film == film.film)
        .order_by(FilmKnowledgeReceipt.id.desc())
        .limit(1)
    ).one()
    changed = film.withdrawn_reason != withdrawal.reason
    facts = {**last.counts, "stands": 0, "new": 0, "updated": 0, "withdrawn": 0}
    receipt: FilmKnowledgeReceipt | None = None
    if changed:
        film.withdrawn_reason, film.changed_at = withdrawal.reason, now
        # Its video belongs to the text he took back. A later text never inherits it, nor its hour.
        film.youtube_id = film.public_at = None
        film.content_sha256 = _fingerprint("withdrawn", withdrawal.reason)
        standing = select(FilmFact).where(
            FilmFact.film == film.film, FilmFact.withdrawn_reason.is_(None)
        )
        for fact in session.scalars(standing):
            fact.withdrawn_reason, fact.changed_at = withdrawal.reason, now
            facts["withdrawn"] += 1
        for note in _notes_of(session, film.film).values():
            if note.state == "open":
                note.state = "gone"
        receipt = FilmKnowledgeReceipt(
            film=film.film,
            received_at=now,
            content_sha256=film.content_sha256,
            counts=facts,
            refused=last.refused,
            refused_notes=last.refused_notes,
        )
        session.add(receipt)
        session.flush()
    return {
        "film": film.film,
        "changed": changed,
        "site": None,
        "facts": facts,
        "refused": last.refused,
        "sources": 0,
        "notes": {"open": 0, "new": 0, "refused": last.refused_notes},
        "receipt": receipt.id if receipt else None,
    }


def _source_count(facts: Collection[Fact | FilmFact]) -> int:
    return len({url for fact in facts for url in fact.urls})


# ─── The state, for the studio's dashboard ───────────────────────────────────


def overview(session: Session, now: datetime) -> dict[str, Any]:
    """Every film with its facts, its refused rows and its proposals, newest delivery first. A film
    that arrives between two of these queries belongs to the next answer."""
    films = session.scalars(select(FilmKnowledge).order_by(FilmKnowledge.changed_at.desc())).all()
    facts: dict[str, list[FilmFact]] = {film.film: [] for film in films}
    for fact in session.scalars(select(FilmFact).where(FilmFact.film.in_(facts))):
        facts[fact.film].append(fact)
    notes: dict[str, list[FilmPageNote]] = {film.film: [] for film in films}
    for note in session.scalars(
        select(FilmPageNote)
        .where(FilmPageNote.film.in_(notes), FilmPageNote.state != "gone")
        .order_by(FilmPageNote.id)
    ):
        notes[note.film].append(note)
    receipts = {
        receipt.film: receipt
        for receipt in session.scalars(
            select(FilmKnowledgeReceipt)
            .distinct(FilmKnowledgeReceipt.film)
            .order_by(FilmKnowledgeReceipt.film, FilmKnowledgeReceipt.id.desc())
        )
    }
    sites = {
        str(row.id): Site(str(row.id), row.name, row.country)
        for row in session.execute(
            select(UnifiedSite.id, UnifiedSite.name, UnifiedSite.country).where(
                UnifiedSite.id.in_([film.site_id for film in films if film.site_id]),
                text(curated_page("unified_sites")),
            )
        )
    }
    rows = [
        _film_row(film, facts[film.film], notes[film.film], receipts[film.film], sites, now)
        for film in films
    ]
    return {
        "at": now.isoformat(),
        "totals": {
            "films": len(rows),
            "public": sum(row["state"] == "public" for row in rows),
            "facts": sum(row["facts"] for row in rows),
            "contested": sum(row["contested"] for row in rows),
            "sources": _source_count([f for fs in facts.values() for f in fs if _stands(f)]),
            "refused": sum(len(row["refused"]) for row in rows),
            "notes_open": sum(
                note.state == "open" for film_notes in notes.values() for note in film_notes
            ),
        },
        "films": rows,
    }


def _stands(fact: FilmFact) -> bool:
    return fact.withdrawn_reason is None


def _film_row(
    film: FilmKnowledge,
    facts: list[FilmFact],
    notes: list[FilmPageNote],
    receipt: FilmKnowledgeReceipt,
    sites: dict[str, Site],
    now: datetime,
) -> dict[str, Any]:
    standing = [fact for fact in facts if _stands(fact)]
    site = sites.get(str(film.site_id))
    return {
        "film": film.film,
        "studio_film": film.studio_film,
        "title": film.title,
        "site": {"name": site.name, "url": site.url} if site else None,
        "state": film_state(film, now),
        "withdrawn_reason": film.withdrawn_reason,
        "text_approved_on": film.text_approved_on.isoformat(),
        "youtube_id": film.youtube_id,
        "public_at": film.public_at.isoformat() if film.public_at else None,
        "facts": len(standing),
        "contested": sum(fact.contested for fact in standing),
        "withdrawn": len(facts) - len(standing),
        "left_out": receipt.counts["left_out"],
        "refused": receipt.refused,
        "sources": _source_count(standing),
        "notes": [note_row(note) for note in notes],
        "refused_notes": receipt.refused_notes,
        "received_at": film.received_at.isoformat(),
        "changed_at": film.changed_at.isoformat(),
    }


# ─── What the readers get ────────────────────────────────────────────────────


@dataclass(frozen=True)
class StandingFact:
    """A fact that stands now, with the film only if the public may know of it."""

    film: str
    fact_id: str
    statement: str
    contested: bool
    quotes: list[str]
    source: str
    urls: list[str]
    as_of: str
    site: Site | None
    site_type: str | None
    period_name: str | None
    public_title: str | None
    video_id: str | None

    @property
    def quoted_at(self) -> str | None:
        """The address whose words the quotations are (`film_knowledge_rules.quoted_at`)."""
        return quoted_at(self.urls, self.quotes)


def standing_facts(
    session: Session, now: datetime, *, keys: Collection[tuple[str, str]] | None = None
) -> list[StandingFact]:
    """The facts that stand, all of them or those named by (film, fact_id). The database decides
    this at the time of the question. The search index only finds."""
    query = (
        select(
            FilmFact,
            FilmKnowledge,
            UnifiedSite.id,
            UnifiedSite.name,
            UnifiedSite.country,
            UnifiedSite.site_type,
            UnifiedSite.period_name,
        )
        .join(FilmKnowledge, FilmKnowledge.film == FilmFact.film)
        .outerjoin(
            UnifiedSite,
            (UnifiedSite.id == FilmKnowledge.site_id) & text(curated_page("unified_sites")),
        )
        .where(FilmFact.withdrawn_reason.is_(None), FilmKnowledge.withdrawn_reason.is_(None))
        .order_by(FilmFact.film, FilmFact.fact_id)
    )
    if keys is not None:
        if not keys:
            return []
        query = query.where(tuple_(FilmFact.film, FilmFact.fact_id).in_(list(keys)))
    facts = []
    for fact, film, site_id, name, country, site_type, period_name in session.execute(query):
        public = film_state(film, now) == "public"
        facts.append(
            StandingFact(
                film=fact.film,
                fact_id=fact.fact_id,
                statement=fact.statement,
                contested=fact.contested,
                quotes=fact.quotes,
                source=fact.source,
                urls=fact.urls,
                as_of=fact.as_of,
                site=Site(str(site_id), name, country) if site_id else None,
                site_type=site_type,
                period_name=period_name,
                public_title=film.title if public else None,
                video_id=film.youtube_id if public else None,
            )
        )
    return facts


# ─── The present page, and the owner's decisions about it ────────────────────


def page_fields(session: Session, prefix: str) -> dict[str, Any] | None:
    """The fields of a site page that a page note can speak of, as they are now."""
    row = session.execute(
        text(
            "SELECT us.id::text AS id, us.name, us.country, us.site_type AS type, "
            "us.period_name AS period, us.period_start AS start, us.period_end AS end, "
            "us.lat, us.lon, us.description, cs.card_description AS card "
            "FROM unified_sites us LEFT JOIN card_stats cs ON cs.site_id = us.id "
            f"WHERE {curated_page('us')} AND LEFT(REPLACE(us.id::text, '-', ''), 8) = :prefix LIMIT 1"
        ),
        {"prefix": prefix},
    ).fetchone()
    return dict(row._mapping) if row else None


def note_row(note: FilmPageNote) -> dict[str, Any]:
    return {
        "id": note.id,
        "kind": note.kind,
        "field": note.field,
        "page_says": note.page_says,
        "fact_ids": note.fact_ids,
        "note": note.note,
        "proposal": note.proposal,
        "state": note.state,
        "decision_words": note.decision_words,
    }


def decide_note(session: Session, note_id: int, state: str, words: str, now: datetime) -> None:
    """Record what the owner said to a proposal. The page itself changes in the write lanes."""
    if state not in DECISIONS:
        raise ValueError(f"{state!r} is no decision, one of {', '.join(DECISIONS)} is")
    if not words.strip():
        raise ValueError("a decision needs the owner's words")
    note = session.get(FilmPageNote, note_id)
    if note is None:
        raise ValueError(f"there is no proposal {note_id}")
    if note.state == "gone":
        raise ValueError(f"proposal {note_id} is gone, a later delivery no longer has it")
    note.state, note.decision_words, note.decided_at = state, words.strip(), now


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The proposals of our films for site pages")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("notes", help="the open proposals")
    listing.add_argument("--all", action="store_true", help="also the decided and the gone ones")
    decide = commands.add_parser("decide", help="record the owner's decision")
    decide.add_argument("id", type=int)
    decide.add_argument("state", choices=DECISIONS)
    decide.add_argument("--words", required=True, help="the owner's words, or the journal entry")
    args = parser.parse_args(argv)

    with get_session() as session:
        if args.command == "decide":
            try:
                decide_note(session, args.id, args.state, args.words, datetime.now(UTC))
            except ValueError as exc:
                parser.error(str(exc))
            print(f"proposal {args.id}: {args.state}")
            return 0
        query = select(FilmPageNote).order_by(FilmPageNote.film, FilmPageNote.id)
        if not args.all:
            query = query.where(FilmPageNote.state == "open")
        for note in session.scalars(query):
            print(f"{note.id} [{note.state}] {note.film}: {note.field}, {note.kind}")
            for name, value in (
                ("the page says", note.page_says),
                ("the note", note.note),
                ("the proposal", note.proposal),
                ("rests on", ", ".join(note.fact_ids)),
                ("decided", note.decision_words),
            ):
                if value:
                    print(f"    {name}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
