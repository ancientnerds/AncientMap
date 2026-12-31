"""The search index over the facts of our films: the Qdrant collection `film_facts`.

One point per fact that stands. The index only finds. What a hit says, and whether it still stands,
comes from the database when the question is asked (`present`), as for sites and stories, so a
withdrawn fact and an unpublished film never leave the search by an old index.

Used by the studio's intake for one film after each delivery, by scripts/build_lyra_index.py for
all of them every night, and by `lyra_tools._hybrid_search` for every hit.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from api.services import lyra_embeddings
from pipeline.database import get_session
from pipeline.lyra.film_knowledge import StandingFact, standing_facts

logger = logging.getLogger(__name__)

COLLECTION = "film_facts"
OUR_CHANNEL = "Ancient Nerds"
_BATCH = 100


def point_id(film: str, fact_id: str) -> str:
    """The point's name inside the index. It can be guessed back to the film, so no result has it."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"film-fact:{film}:{fact_id}"))


def _public_id(fact: StandingFact) -> str:
    """The name of a hit outside: made of what the hit says anyway, so it tells nothing more."""
    site = fact.site.id if fact.site else ""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, json.dumps([site, fact.statement])))


def _embed_text(fact: StandingFact) -> str:
    """The statement with its place in front: the question names the place, a statement about a
    letter or a tool may not name its country."""
    place = f"{fact.site.name}, {fact.site.country}" if fact.site else ""
    return " | ".join(part for part in (place, fact.statement, fact.source) if part)


def _payload(fact: StandingFact) -> dict[str, Any]:
    """What the index itself needs: the key of the row and the fields that a search filters by."""
    payload = {
        "film": fact.film,
        "fact_id": fact.fact_id,
        "site_id": fact.site.id if fact.site else None,
        "country": fact.site.country if fact.site else None,
        "site_type": fact.site_type,
        "period_name": fact.period_name,
    }
    text = json.dumps([_embed_text(fact), payload], ensure_ascii=False, sort_keys=True)
    payload["content_hash"] = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return payload


def _film_filter(film: str | None) -> Any:
    from qdrant_client.models import FieldCondition, Filter, MatchValue

    if film is None:
        return None
    return Filter(must=[FieldCondition(key="film", match=MatchValue(value=film))])


def _indexed(client: Any, film: str | None) -> dict[str, str | None]:
    """{point id: content hash} of the collection, of one film or of all."""
    found: dict[str, str | None] = {}
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=COLLECTION,
            scroll_filter=_film_filter(film),
            limit=1000,
            offset=offset,
            with_payload=["content_hash"],
            with_vectors=False,
        )
        found.update({str(p.id): (p.payload or {}).get("content_hash") for p in points})
        if offset is None:
            return found


def sync(film: str | None = None) -> dict[str, int]:
    """Bring the index of one film, or of all, to what stands in the database now.

    The index is read before the database. So a delivery that commits in between is never taken for
    a leftover and deleted, and a film's own run and the nightly one may overlap.
    """
    from qdrant_client.models import PointIdsList, PointStruct, SparseVector

    client = lyra_embeddings.get_qdrant_client()
    lyra_embeddings.ensure_collection(client, COLLECTION)
    indexed = _indexed(client, film)
    with get_session() as session:
        facts = [
            fact
            for fact in standing_facts(session, datetime.now(UTC))
            if film is None or fact.film == film
        ]
    rows = {point_id(fact.film, fact.fact_id): (fact, _payload(fact)) for fact in facts}
    stale: list[int | str | uuid.UUID] = [found for found in indexed if found not in rows]
    if stale:
        client.delete(collection_name=COLLECTION, points_selector=PointIdsList(points=stale))
    changed = [
        (key, fact, payload)
        for key, (fact, payload) in rows.items()
        if indexed.get(key) != payload["content_hash"]
    ]
    for start in range(0, len(changed), _BATCH):
        batch = changed[start : start + _BATCH]
        texts = [_embed_text(fact) for _, fact, _ in batch]
        dense = lyra_embeddings.get_embeddings("index").embed_documents(texts)
        sparse = list(lyra_embeddings.get_sparse_model().embed(texts))
        client.upsert(
            collection_name=COLLECTION,
            points=[
                PointStruct(
                    id=key,
                    vector={
                        "dense": dense_vector,
                        "bm25": SparseVector(
                            indices=sparse_vector.indices.tolist(),
                            values=sparse_vector.values.tolist(),
                        ),
                    },
                    payload=payload,
                )
                for (key, _, payload), dense_vector, sparse_vector in zip(
                    batch, dense, sparse, strict=True
                )
            ],
        )
    result = {"stands": len(rows), "written": len(changed), "deleted": len(stale)}
    logger.info("Film facts indexed (%s): %s", film or "all films", result)
    return result


def counts(films: list[str]) -> dict[str, int] | None:
    """How many facts of each film the index holds now, or None when it cannot be asked."""
    try:
        client = lyra_embeddings.get_qdrant_client()
        if COLLECTION not in {c.name for c in client.get_collections().collections}:
            return dict.fromkeys(films, 0)
        return {
            film: client.count(COLLECTION, count_filter=_film_filter(film), exact=True).count
            for film in films
        }
    except Exception as exc:
        logger.warning("Cannot ask the index for the films' facts (%s)", type(exc).__name__)
        return None


def present(points: list[Any]) -> list[Any]:
    """The hits of a search as the database has them now, order kept, withdrawn ones gone.

    A result names the original source. Of the film it says something only when it is public.
    """
    keys = {
        (p.payload["film"], p.payload["fact_id"]): p.id for p in points if p.payload is not None
    }
    with get_session() as session:
        facts = standing_facts(session, datetime.now(UTC), keys=list(keys))
    by_point = {str(keys[fact.film, fact.fact_id]): fact for fact in facts}
    return [
        SimpleNamespace(id=_public_id(by_point[str(p.id)]), payload=_result(by_point[str(p.id)]))
        for p in points
        if str(p.id) in by_point
    ]


def _result(fact: StandingFact) -> dict[str, Any]:
    result: dict[str, Any] = {
        "name": fact.site.name if fact.site else None,
        "site_id": fact.site.id if fact.site else None,
        "country": fact.site.country if fact.site else None,
        "description": fact.statement,
        "contested": fact.contested,
        "source": fact.source,
        "source_urls": fact.urls,
        "quoted_at": fact.quoted_at,
        "text_preview": " … ".join(fact.quotes),
    }
    if fact.as_of:
        result["as_of"] = fact.as_of
    if fact.video_id:
        result["our_film"] = {
            "title": fact.public_title,
            "channel": OUR_CHANNEL,
            "video_id": fact.video_id,
        }
    return result
