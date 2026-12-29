"""Archive completion: the full text of every source a moderated claim cites (spec 2.3).

HTTP runs through httpx.MockTransport; the database seams (best_archive_rows,
archive_documents, record_run_links, load_transcript) are replaced by recorders.
"""

from __future__ import annotations

import asyncio
import io
import threading

import httpx
import pytest

from pipeline.lyra import archive_completion as ac
from pipeline.lyra.research_state import ResearchAngle
from pipeline.lyra.theo_citations import CitationRegistry
from pipeline.lyra.training_corpus import SNIPPET_CONTENT_TYPE, DomainPolicy

REQ = "11111111-2222-3333-4444-555555555555"
MISSING_SID = "deadbeef0000"


def minimal_pdf(text: str) -> bytes:
    """A one-page PDF whose text pypdf extracts (verified with pypdf 6.19.0)."""
    stream = f"BT /F1 12 Tf 72 712 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n".encode() + body + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n".encode())
    out.write(b"0000000000 65535 f \n")
    for offset in offsets:
        out.write(f"{offset:010d} 00000 n \n".encode())
    out.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return out.getvalue()


# --- pure helpers -------------------------------------------------------------


def test_wikipedia_goes_through_the_rest_html_endpoint():
    assert ac.resolve_fetch_url("https://en.wikipedia.org/wiki/G%C3%B6bekli_Tepe") == (
        "wikipedia",
        "https://en.wikipedia.org/api/rest_v1/page/html/G%C3%B6bekli_Tepe",
    )


def test_doi_and_ordinary_pages_are_plain_web_fetches():
    assert ac.resolve_fetch_url("https://doi.org/10.1000/xyz") == (
        "web",
        "https://doi.org/10.1000/xyz",
    )
    assert ac.resolve_fetch_url("https://en.wikipedia.org/w/index.php?title=X") == (
        "web",
        "https://en.wikipedia.org/w/index.php?title=X",
    )


@pytest.mark.parametrize(
    ("url", "video_id"),
    [
        ("https://youtu.be/dQw4w9WgXcQ?t=30", "dQw4w9WgXcQ"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=5", "dQw4w9WgXcQ"),
        ("https://m.youtube.com/shorts/dQw4w9WgXcQ", "dQw4w9WgXcQ"),
        # Not 11 characters: YOUTUBE_ID_RE (theo_publishing, the one definition) refuses it.
        ("https://youtu.be/dQw4w9WgXc", None),
        ("https://www.youtube.com/channel/UC123", None),
        ("https://example.com/watch?v=dQw4w9WgXcQ", None),
    ],
)
def test_youtube_video_id(url, video_id):
    assert ac.youtube_video_id(url) == video_id
    assert (ac.resolve_fetch_url(url)[0] == "youtube") is (video_id is not None)


def test_limits_come_from_the_environment(monkeypatch):
    monkeypatch.delenv("THEO_ARCHIVE_COMPLETION_MAX_S", raising=False)
    monkeypatch.delenv("THEO_ARCHIVE_COMPLETION_CONCURRENCY", raising=False)
    assert ac.archive_completion_limits() == (1800.0, 4)
    monkeypatch.setenv("THEO_ARCHIVE_COMPLETION_MAX_S", "600")
    monkeypatch.setenv("THEO_ARCHIVE_COMPLETION_CONCURRENCY", "2")
    assert ac.archive_completion_limits() == (600.0, 2)
    monkeypatch.setenv("THEO_ARCHIVE_COMPLETION_CONCURRENCY", "0")
    with pytest.raises(ValueError, match="at least 1"):
        ac.archive_completion_limits()
    monkeypatch.setenv("THEO_ARCHIVE_COMPLETION_CONCURRENCY", "2")
    # Above the worker's stall grace (2700 s) the guard would kill a finished run.
    monkeypatch.setenv("THEO_ARCHIVE_COMPLETION_MAX_S", "3000")
    with pytest.raises(ValueError, match="between 1 and 2400 s"):
        ac.archive_completion_limits()


def test_pdf_text_is_extracted():
    pytest.importorskip("pypdf")
    assert "Baalbek trilithon weighs 800 tonnes" in ac.pdf_text(
        minimal_pdf("Baalbek trilithon weighs 800 tonnes")
    )


def test_unreadable_pdf_is_a_recorded_failure():
    pytest.importorskip("pypdf")
    with pytest.raises(ac.ArchiveFetchError, match="unreadable PDF"):
        ac.pdf_text(b"%PDF-1.4 this is not a pdf")


async def test_fetch_document_reads_pdf_and_rejects_other_binaries():
    pytest.importorskip("pypdf")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith(".pdf"):
            return httpx.Response(
                200,
                content=minimal_pdf("Roman capstans"),
                headers={"content-type": "application/pdf"},
            )
        return httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await ac.fetch_document(client, "https://a.example/paper.pdf")
        assert "Roman capstans" in page.text
        assert page.html == ""
        with pytest.raises(ac.ArchiveFetchError, match="unsupported content type"):
            await ac.fetch_document(client, "https://a.example/figure.png")


# --- the whole step ---------------------------------------------------------


def _handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == "https://site.example/page":
        return httpx.Response(
            200, html="<html><body><p>Baalbek quarry blocks weigh 1,000 tonnes.</p></body></html>"
        )
    if url == "https://en.wikipedia.org/api/rest_v1/page/html/Baalbek":
        return httpx.Response(
            200, html="<html><body><p>Baalbek is a city in Lebanon.</p></body></html>"
        )
    if url == "https://doi.org/10.1000/xyz":
        return httpx.Response(302, headers={"location": "https://publisher.example/article"})
    if url == "https://publisher.example/article":
        return httpx.Response(403, html="blocked")
    if url == "https://reserved.example/paper":
        return httpx.Response(200, html="<html><body><p>Reserved text body.</p></body></html>")
    if url == "https://broken.example/x":
        return httpx.Response(500, text="oops")
    raise AssertionError(f"unexpected fetch {url}")


class _Recorder:
    def __init__(self) -> None:
        self.documents: list = []
        self.links: list = []


@pytest.fixture
def seams(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr(
        ac, "archive_documents", lambda docs: rec.documents.extend(docs) or len(docs)
    )
    monkeypatch.setattr(
        ac, "record_run_links", lambda request_id, links: rec.links.extend(links) or len(links)
    )
    monkeypatch.setattr(
        ac,
        "load_transcript",
        lambda video_id: "Transcript of the talk." if video_id == "dQw4w9WgXcQ" else "",
    )

    async def policy(host: str) -> DomainPolicy:
        return DomainPolicy(reserved_paths=("/",)) if host == "reserved.example" else DomainPolicy()

    monkeypatch.setattr(ac, "fetch_domain_policy", policy)
    monkeypatch.setattr(
        ac,
        "_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(_handler), follow_redirects=True),
    )
    return rec


def _registry_and_ids():
    registry = CitationRegistry()
    ids = {
        "page": registry.register_source(url="https://site.example/page", title="Page", snippet=""),
        "wiki": registry.register_source(
            url="https://en.wikipedia.org/wiki/Baalbek", title="Baalbek", snippet=""
        ),
        "doi": registry.register_source(
            url="https://doi.org/10.1000/xyz", title="Paper", snippet=""
        ),
        "video": registry.register_source(
            url="https://youtu.be/dQw4w9WgXcQ?t=30", title="Talk", snippet=""
        ),
        "known": registry.register_source(
            url="https://old.example/known", title="Known", snippet=""
        ),
        "reserved": registry.register_source(
            url="https://reserved.example/paper", title="Reserved", snippet=""
        ),
        "broken": registry.register_source(
            url="https://broken.example/x", title="Broken", snippet="An abstract."
        ),
    }
    return registry, ids


async def test_every_cited_source_ends_classified_and_recorded(seams, monkeypatch):
    registry, ids = _registry_and_ids()
    monkeypatch.setattr(
        ac,
        "best_archive_rows",
        lambda source_ids, *, with_text: {
            ids["known"]: {
                "source_id": ids["known"],
                "url": "https://old.example/known",
                "content_type": "text/html",
                "text_chars": 5000,
                "fetched_at": None,
                "tdm_opt_out": False,
                "full_text": None,
            }
        },
    )
    moderated = {"final_claims": [{"claim": "c", "source_ids": [*ids.values(), MISSING_SID]}]}
    angles = [
        ResearchAngle(id="ang1", topic="t", description="d", source_ids=[ids["page"], ids["wiki"]])
    ]

    stats = await ac.complete_archive(
        REQ, registry, moderated, angles, max_seconds=30, concurrency=3
    )

    assert (
        stats.cited_sources,
        stats.full_text,
        stats.tdm_reserved,
        stats.abstract_only,
        stats.missing,
    ) == (
        8,
        4,
        1,
        1,
        2,
    )
    assert stats.timed_out is False
    reasons = {failure["source_id"]: failure["reason"] for failure in stats.failures}
    assert reasons[MISSING_SID] == "source id is not in the citation registry"
    assert reasons[ids["doi"]].startswith("HTTP 403 from https://publisher.example/article")
    assert reasons[ids["broken"]].startswith("HTTP 500")
    assert set(reasons) == {MISSING_SID, ids["doi"], ids["broken"]}

    documents = {doc.source_id: doc for doc in seams.documents}
    assert set(documents) == {
        ids["page"],
        ids["wiki"],
        ids["video"],
        ids["reserved"],
        ids["broken"],
    }
    assert documents[ids["page"]].full_text == "Baalbek quarry blocks weigh 1,000 tonnes."
    assert documents[ids["wiki"]].full_text == "Baalbek is a city in Lebanon."
    assert documents[ids["video"]].content_type == ac.TRANSCRIPT_CONTENT_TYPE
    assert documents[ids["reserved"]].tdm_opt_out is True
    assert documents[ids["reserved"]].tdm_signal == "tdmrep"
    assert documents[ids["broken"]].content_type == SNIPPET_CONTENT_TYPE
    assert documents[ids["broken"]].full_text == "An abstract."

    links = {link["source_id"]: link for link in seams.links}
    assert set(links) == set(ids.values())
    assert all(link["cited"] is True for link in links.values())
    assert links[ids["page"]]["angle_id"] == "ang1"
    assert links[ids["doi"]]["angle_id"] == ""


async def test_blank_transcript_and_snippet_are_missing_not_archived_text(seams, monkeypatch):
    registry, ids = _registry_and_ids()
    registry.sources[ids["broken"]].snippet = " \n\t"
    monkeypatch.setattr(ac, "best_archive_rows", lambda source_ids, *, with_text: {})
    monkeypatch.setattr(ac, "load_transcript", lambda video_id: " \n\t")
    moderated = {"final_claims": [{"source_ids": [ids["broken"], ids["video"]]}]}
    stats = await ac.complete_archive(REQ, registry, moderated, [], max_seconds=30, concurrency=2)
    assert (stats.full_text, stats.abstract_only, stats.missing) == (0, 0, 2)
    assert len(stats.failures) == 2
    assert seams.documents == []


async def test_time_budget_is_enforced_and_recorded(seams, monkeypatch):
    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200, html="<p>late</p>")

    monkeypatch.setattr(
        ac,
        "_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(slow), follow_redirects=True),
    )
    monkeypatch.setattr(ac, "best_archive_rows", lambda source_ids, *, with_text: {})
    registry = CitationRegistry()
    sid = registry.register_source(url="https://slow.example/p", title="Slow", snippet="")
    moderated = {"final_claims": [{"claim": "c", "source_ids": [sid]}]}

    stats = await ac.complete_archive(REQ, registry, moderated, [], max_seconds=0.1, concurrency=2)

    assert stats.timed_out is True
    assert stats.missing == 1
    assert stats.failures == [
        {
            "source_id": sid,
            "url": "https://slow.example/p",
            "reason": "archive completion time budget exhausted",
        }
    ]


# --- per-source failures and bounds -----------------------------------------------


def _mock_client(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


def _unusable_url_handler(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == "https://site.example/page":
        return httpx.Response(
            200, html="<html><body><p>Baalbek quarry blocks weigh 1,000 tonnes.</p></body></html>"
        )
    if url == "https://redirect.example/r":
        return httpx.Response(302, headers={"location": "https://xn--a.com/"})
    raise AssertionError(f"unexpected fetch {url}")


async def test_an_unusable_url_fails_its_source_only(seams, monkeypatch):
    """URLs is_public_http_url and the registry accept but httpx cannot request.

    They used to escape _fetch_all and fail the whole run (review of 32b69ad).
    """
    monkeypatch.setattr(ac, "_client", _mock_client(_unusable_url_handler))
    monkeypatch.setattr(ac, "best_archive_rows", lambda source_ids, *, with_text: {})
    registry = CitationRegistry()
    ids = {
        "good": registry.register_source(url="https://site.example/page", title="Page", snippet=""),
        # IDNA-invalid host: idna's InvalidCodepoint (a ValueError); no abstract, so missing.
        "idna": registry.register_source(url="https://xn--a.com/paper", title="Host", snippet=""),
        # A 302 to such a host; the abstract is archived instead.
        "redirect": registry.register_source(
            url="https://redirect.example/r", title="Redirect", snippet="An abstract."
        ),
        # httpx.InvalidURL: a host IDNA cannot encode.
        "invalid": registry.register_source(
            url="https://exämple⁄.com/", title="Invalid", snippet=""
        ),
    }
    moderated = {"final_claims": [{"claim": "c", "source_ids": list(ids.values())}]}

    stats = await ac.complete_archive(REQ, registry, moderated, [], max_seconds=30, concurrency=2)

    assert (stats.cited_sources, stats.full_text, stats.abstract_only, stats.missing) == (
        4,
        1,
        1,
        2,
    )
    reasons = {failure["source_id"]: failure["reason"] for failure in stats.failures}
    assert set(reasons) == {ids["idna"], ids["redirect"], ids["invalid"]}
    assert reasons[ids["idna"]].startswith(
        "unusable URL fetching 'https://xn--a.com/paper': InvalidCodepoint"
    )
    assert reasons[ids["redirect"]].startswith(
        "unusable URL fetching 'https://redirect.example/r': InvalidCodepoint"
    )
    assert reasons[ids["invalid"]].startswith("unusable URL fetching")
    assert "InvalidURL" in reasons[ids["invalid"]]
    documents = {doc.source_id: doc for doc in seams.documents}
    assert set(documents) == {ids["good"], ids["redirect"]}
    assert documents[ids["good"]].full_text == "Baalbek quarry blocks weigh 1,000 tonnes."
    assert documents[ids["redirect"]].content_type == SNIPPET_CONTENT_TYPE


async def test_an_oversized_pdf_is_refused_with_a_recorded_reason(seams, monkeypatch):
    monkeypatch.setattr(ac, "_MAX_PDF_BYTES", 1000)
    served = {"chunks": 0}

    async def endless_pdf():
        for _ in range(10_000):
            served["chunks"] += 1
            yield b"0" * 600

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/declared.pdf":
            # httpx sets Content-Length: 5000 for bytes content.
            return httpx.Response(
                200, content=b"%PDF" + b"0" * 4996, headers={"content-type": "application/pdf"}
            )
        if request.url.path == "/streamed.pdf":
            # No Content-Length (chunked): the reader has to stop on its own.
            return httpx.Response(
                200, content=endless_pdf(), headers={"content-type": "application/pdf"}
            )
        raise AssertionError(f"unexpected fetch {request.url}")

    monkeypatch.setattr(ac, "_client", _mock_client(handler))
    monkeypatch.setattr(ac, "best_archive_rows", lambda source_ids, *, with_text: {})
    registry = CitationRegistry()
    declared = registry.register_source(
        url="https://big.example/declared.pdf", title="Thesis", snippet="Thesis abstract."
    )
    streamed = registry.register_source(
        url="https://big.example/streamed.pdf", title="Report", snippet=""
    )
    moderated = {"final_claims": [{"claim": "c", "source_ids": [declared, streamed]}]}

    stats = await ac.complete_archive(REQ, registry, moderated, [], max_seconds=30, concurrency=2)

    reasons = {failure["source_id"]: failure["reason"] for failure in stats.failures}
    assert reasons == {
        declared: "PDF larger than 1000 bytes (Content-Length 5000) from "
        "https://big.example/declared.pdf",
        streamed: "PDF larger than 1000 bytes from https://big.example/streamed.pdf",
    }
    assert served["chunks"] == 2  # 1200 bytes read, then the stream is closed
    assert (stats.full_text, stats.abstract_only, stats.missing) == (0, 1, 1)


async def test_html_is_read_only_up_to_max_html_chars(monkeypatch):
    monkeypatch.setattr(ac, "MAX_HTML_CHARS", 250)
    served = {"chunks": 0}

    async def endless_page():
        yield b"<html><body><p>"
        for _ in range(10_000):
            served["chunks"] += 1
            yield b"Baalbek " * 12  # 96 bytes

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=endless_page(), headers={"content-type": "text/html"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        page = await ac.fetch_document(client, "https://long.example/page")

    assert len(page.html) == 250
    assert page.text.startswith("Baalbek Baalbek")
    assert served["chunks"] == 3  # 15 + 3 * 96 = 303 characters >= 250, then the stream closes


async def test_pdf_parsing_leaves_the_time_budget_able_to_fire(seams, monkeypatch):
    """pypdf runs in a worker thread: a slow parse cannot hold the event loop past the budget."""
    release = threading.Event()

    def stuck_pdf_text(data: bytes) -> str:
        release.wait(10)
        return "late"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"%PDF-1.4", headers={"content-type": "application/pdf"})

    monkeypatch.setattr(ac, "pdf_text", stuck_pdf_text)
    monkeypatch.setattr(ac, "_client", _mock_client(handler))
    monkeypatch.setattr(ac, "best_archive_rows", lambda source_ids, *, with_text: {})
    registry = CitationRegistry()
    sid = registry.register_source(url="https://slow.example/p.pdf", title="Slow", snippet="")
    moderated = {"final_claims": [{"claim": "c", "source_ids": [sid]}]}

    try:
        stats = await ac.complete_archive(
            REQ, registry, moderated, [], max_seconds=0.3, concurrency=1
        )
    finally:
        release.set()

    assert stats.timed_out is True
    assert stats.duration_s < 2
    assert stats.failures[0]["reason"] == "archive completion time budget exhausted"
