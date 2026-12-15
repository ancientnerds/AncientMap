"""
SEO-friendly HTML article and news archive routes.

Serves full HTML pages (not JSON) for search engine crawling.
These routes live outside /api/ so nginx proxies them directly.
"""

import logging

from fastapi import APIRouter, Depends, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session, joinedload

from api.seo_shell import ssr_shell_response
from api.services.site_comparisons import site_comparison
from api.services.story_related import StoryRow, related_stories
from pipeline.article_html_renderer import (
    journal_citation_anchors,
    journal_thumbnail,
    markdown_to_html,
    normalize_citation_markers,
    parse_web_citations,
    reading_minutes,
    render_error_html,
    render_medium_copy_html,
    story_recovery_html,
)
from pipeline.database import NewsArticle, NewsItem, NewsVideo, UnifiedSite, get_db
from pipeline.news_visibility import public_story_criteria
from pipeline.utils.public_sites import RETIRED
from pipeline.utils.slugs import BASE_URL, slugify, story_id_from_slug, story_slug

logger = logging.getLogger(__name__)
router = APIRouter()

_HTML_HEADERS = {"Cache-Control": "public, max-age=3600"}
_HTML_HEADERS_SHORT = {"Cache-Control": "public, max-age=1800"}

STORIES_PER_PAGE = 50

#: Newest stories offered on a withdrawn story's 410 page.
GONE_PAGE_STORIES = 5


def story_page_query(db: Session):
    """
    Every story that HAS a page at /news-archive/{slug}.

    A story needs a body to render AND a significance the scorer did not
    reject. Speculative stories are part of this set since 2026-08-20: they
    were excluded by accident of the first SEO commit (29a3711), which used
    one filter for "has a page" and "belongs in the index". That left 505 of
    3,176 stories reachable in the app but 404 on their own URL — while 62
    stories carrying a speculative *tag* under a different category had pages
    all along. They are served, but marked noindex in storyMeta(), so the
    fringe stays out of Google.

    The significance clause mirrors /api/news/feed (news.py) exactly. Until
    2026-09-11 this query asked only for post_text, so the 767 items the
    scorer had rejected with significance 1 — "not archaeology" — vanished
    from the feed but kept a live, indexable page. Since 2026-10-09 an unscored
    story (significance NULL) has no page yet either (news_visibility).
    """
    return db.query(NewsItem).join(NewsVideo).filter(*public_story_criteria())


def public_stories_query(db: Session):
    """
    The stories we advertise to crawlers: archive listing, sitemap, related
    links, site pages.

    Authoritative for the *index*, not for what exists — a story outside
    this set still has a page (see story_page_query), it just isn't linked
    from a crawl hub and carries noindex.
    """
    return story_page_query(db).filter(
        (NewsItem.news_category != "speculative") | (NewsItem.news_category.is_(None))
    )


@router.get("/articles/")
async def articles_listing(db: Session = Depends(get_db)):
    """HTML listing of all journals — the crawlable hub linking every article page."""
    articles = db.query(NewsArticle).order_by(NewsArticle.created_at.desc()).all()

    # Since react-ssr Task 13 the sidecar renders head and body from this
    # payload (articleIndexMeta + ArticleIndexFromPayload); Python only
    # fetches data. The cards carry the same fields the listing has always
    # shown — slug, title, summary, week range — plus the issue's own lead
    # picture and reading time. Until 2026-10-12 the payload held only the
    # first three, so the hub rendered as a bare text list while /articles.html
    # drew hero image and thumbnails; journal_thumbnail() is now the single
    # definition of which picture stands for an issue.
    return ssr_shell_response(
        "articles.html",
        {
            "type": "articleIndex",
            "articles": [
                {
                    "slug": slugify(a.title),
                    "title": a.title,
                    "summary": a.summary,
                    "thumbnail_url": journal_thumbnail(a.content, a.title),
                    "week_start": a.week_start.isoformat() if a.week_start else None,
                    "week_end": a.week_end.isoformat() if a.week_end else None,
                    "reading_minutes": reading_minutes(a.content),
                }
                for a in articles
            ],
        },
        _HTML_HEADERS,
    )


@router.get("/articles/{slug}")
async def article_page(slug: str, db: Session = Depends(get_db)):
    """Full HTML article page by slug."""
    # Find article by matching slugified title
    articles = db.query(NewsArticle).all()
    article = None
    for a in articles:
        if slugify(a.title) == slug:
            article = a
            break

    if not article:
        return Response(
            content=render_error_html("Article"),
            media_type="text/html",
            status_code=404,
            headers={"Cache-Control": "public, max-age=300"},
        )

    # Raw snake_case row fields (react-ssr Task 13); date formatting is a
    # display decision (src/seo/display.ts). body_html stays Python-markdown
    # on purpose (nh3-sanitized in markdown_to_html) — React injects the
    # finished HTML instead of re-rendering the markdown. Journals carry no
    # hero image; og:image falls back to the default, exactly like the
    # Python fragment did.
    #
    # `id` and `quality_report` arrived with the reader consolidation
    # (2026-10-12): the index page needs `id` for the citation popovers'
    # /news/articles/{id}/citations, and the quality_report panel the owner
    # reads used to live only in the standalone SPA reader, which is being
    # retired. The column is the row's own JSONB, passed through as stored.
    #
    # The citations are linked here, in the served HTML, so a crawler and a
    # reader without JavaScript get the links the SPA reader used to build in
    # the browser. Grouped markers ("[6, 7]") are split before the Markdown, the
    # anchors are injected after the sanitizer (journal_citation_anchors).
    body_md = normalize_citation_markers(article.content)
    return ssr_shell_response(
        "articles.html",
        {
            "type": "article",
            "slug": slug,
            "id": article.id,
            "title": article.title,
            "summary": article.summary,
            "published_at": (article.published_at.isoformat() if article.published_at else None),
            "hero_image_url": None,
            "quality_report": article.quality_report,
            "body_html": journal_citation_anchors(
                markdown_to_html(body_md), parse_web_citations(body_md)
            ),
        },
        _HTML_HEADERS,
    )


@router.get("/articles/{slug}/medium")
async def article_medium_copy(slug: str, db: Session = Depends(get_db)):
    """Clean, light-themed article page for copying into Medium's editor."""
    articles = db.query(NewsArticle).all()
    article = None
    for a in articles:
        if slugify(a.title) == slug:
            article = a
            break

    if not article:
        return Response(
            content=render_error_html("Article"),
            media_type="text/html",
            status_code=404,
        )

    html = render_medium_copy_html(
        title=article.title,
        content_md=article.content,
        canonical_url=f"{BASE_URL}/articles/{slug}",
    )
    return Response(content=html, media_type="text/html")


def _like_escape(term: str) -> str:
    """Literal ILIKE pattern: a user's "100%" must not act as a wildcard."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _render_news_archive_page(page: int, db: Session, q: str = "") -> Response:
    """Render one paginated page of the news archive, optionally filtered.

    q is the archive search box (plain GET form, works without JS). The
    results stay server-rendered like the listing itself; the ?q= URLs are
    noindex (storyArchiveMeta) so the search space never enters the index.
    """
    q = q.strip()[:100]
    base = public_stories_query(db)
    if q:
        pattern = f"%{_like_escape(q)}%"
        base = base.filter(
            or_(
                NewsItem.headline.ilike(pattern, escape="\\"),
                NewsItem.summary.ilike(pattern, escape="\\"),
            )
        )
    total_count = base.count()
    total_pages = max(1, -(-total_count // STORIES_PER_PAGE))  # ceil division

    if page < 1 or (page > total_pages):
        return Response(
            content=render_error_html("Page"),
            media_type="text/html",
            status_code=404,
            headers={"Cache-Control": "public, max-age=300"},
        )

    items = (
        base.options(
            joinedload(NewsItem.video).joinedload(NewsVideo.channel),
            joinedload(NewsItem.site),
        )
        .order_by(NewsVideo.published_at.desc(), NewsItem.created_at.desc())
        .offset((page - 1) * STORIES_PER_PAGE)
        .limit(STORIES_PER_PAGE)
        .all()
    )

    # Raw snake_case row fields (react-ssr Task 14); blurbs and date display
    # live in src/seo/. The joinedloads above already fetch video + site; the
    # listing used to drop both and render title-plus-blurb cards only
    # (2026-08-08).
    return ssr_shell_response(
        "story.html",
        {
            "type": "storyArchive",
            "page": page,
            "total_pages": total_pages,
            "total": total_count,
            "q": q,
            "stories": [
                {
                    "slug": story_slug(item.headline, item.id),
                    "headline": item.headline,
                    "summary": item.summary,
                    "published_at": (
                        item.video.published_at
                        if item.video and item.video.published_at
                        else item.created_at
                    ).isoformat(),
                    "news_category": item.news_category,
                    "site_name": item.site.name if item.site else (item.site_name_extracted or ""),
                    "channel_name": (
                        item.video.channel.name if item.video and item.video.channel else ""
                    ),
                    "speculative_tag": item.speculative_tag,
                    # 2,190 of 2,248 stories have one. /news-archive/ showed 2
                    # images, /news.html showed 74 (audit 2026-08-09).
                    "screenshot_url": item.screenshot_url,
                }
                for item in items
            ],
        },
        _HTML_HEADERS_SHORT,
    )


@router.get("/news-archive/")
async def news_archive(q: str = "", db: Session = Depends(get_db)):
    """First page of the crawlable news archive; ?q= filters it."""
    return await _render_news_archive_page(1, db, q)


@router.get("/news-archive/page/{page}")
async def news_archive_page(page: int, q: str = "", db: Session = Depends(get_db)):
    """Subsequent pages of the crawlable news archive; ?q= filters them."""
    return await _render_news_archive_page(page, db, q)


def _story_row(
    item_id: int,
    headline: str,
    tags: list | None,
    site_id,
    site_name_extracted: str | None,
    site_name: str | None,
    site_country: str | None,
    significance: int | None,
    created_at,
    news_category: str | None,
) -> StoryRow:
    """A story as the ranking reads it; the place is the matched site's name,
    else the extractor's raw find (what the page shows as "Site mentioned")."""
    if significance is None:
        raise ValueError("A public story requires a significance score")
    return StoryRow(
        id=item_id,
        headline=headline,
        tags=tuple(tags or ()),
        site_id=str(site_id) if site_id else "",
        place=site_name or site_name_extracted or "",
        country=site_country or "",
        significance=significance,
        created_at=created_at,
        news_category=news_category or "",
    )


def _related_stories(db: Session, item: NewsItem) -> list[dict]:
    """Other stories worth reading after this one: same site, same place,
    same country, shared topic words, a specific category last — the rules
    and the 2026-10-20 measurement are in api/services/story_related.py.

    Candidates are the index set (public_stories_query), loaded in one
    column query: 2,317 rows on 2026-10-20.
    """
    candidates = [
        _story_row(*r)
        for r in public_stories_query(db)
        # A retired site has no page and no place in the scope (E4): its name and
        # country do not make two stories related.
        .outerjoin(
            UnifiedSite,
            and_(
                NewsItem.site_id == UnifiedSite.id,
                UnifiedSite.scope_status.is_distinct_from(RETIRED),
            ),
        )
        .with_entities(
            NewsItem.id,
            NewsItem.headline,
            NewsItem.tags,
            UnifiedSite.id,
            NewsItem.site_name_extracted,
            UnifiedSite.name,
            UnifiedSite.country,
            NewsItem.significance,
            NewsItem.created_at,
            NewsItem.news_category,
        )
        .all()
    ]
    site = item.site if item.site and item.site.scope_status != RETIRED else None
    story = _story_row(
        item.id,
        item.headline,
        item.tags,
        site.id if site else None,
        item.site_name_extracted,
        site.name if site else None,
        site.country if site else None,
        item.significance,
        item.created_at,
        item.news_category,
    )
    return [
        {
            "slug": story_slug(r.headline, r.id),
            "headline": r.headline,
            "kind": kind,
        }
        for r, kind in related_stories(story, candidates)
    ]


def story_payload(item: NewsItem, related: list[dict]) -> dict:
    """One story as the frontend consumes it — anRoute.ts::StoryRoute.

    Raw snake_case row fields (react-ssr Task 14) — the richest payload in
    the system. Display decisions live in src/seo/ and StoryArticle: the
    http(s) source filter, the &t= video deeplink, screenshot
    absolutization, blurbs and date formatting.

    The caller must have joinedload-ed video→channel and site; every access
    below is on an already-loaded relation.
    """
    video = item.video
    site = item.site
    return {
        "id": item.id,
        "headline": item.headline,
        "summary": item.summary,
        "facts": item.facts,
        "post_text": item.post_text,
        "site_name": site.name if site else (item.site_name_extracted or ""),
        "site_id": str(site.id) if site else "",
        "site_country": site.country if site else "",
        # Same three fields the feed hands the cards (news.py:339-341), so
        # the story page can render the SAME badge components instead of
        # its own chip. The site is already joinedload-ed — no extra query.
        # Missing here since the Python renderer, which had no badges at all.
        "site_type": site.site_type if site else None,
        "site_period_name": site.period_name if site else None,
        "site_period_start": site.period_start if site else None,
        "significance": item.significance,
        # /sites/{country}/{slug} serves curated sites only (_CURATED_WHERE
        # in sites_html.py). Linking a bulk-imported site there is a 404 —
        # 268 published stories did exactly that until 2026-08-09 — and a
        # retired one (E4, migration 0020) is a 410.
        "site_curated": bool(
            site and site.source_id == "ancient_nerds" and site.scope_status != RETIRED
        ),
        "screenshot_url": item.screenshot_url,
        "youtube_url": f"https://www.youtube.com/watch?v={video.id}" if video else "",
        "video_title": video.title if video else "",
        "channel_name": video.channel.name if video and video.channel else "",
        "published_at": (
            video.published_at if video and video.published_at else item.created_at
        ).isoformat(),
        # The row's own creation time (naive UTC): storyMeta() serves a story created on
        # or after 2026-11-11 with a noindex for Google only (owner decisions D141/O22).
        "created_at": item.created_at.isoformat(),
        "news_category": item.news_category,
        # Stored per story since the tweet-verifier work, never rendered
        # until 2026-08-08: researched web sources, the exact video offset,
        # and the pipeline's own speculative label. Title and link only since
        # O22 (2026-11-10): the search-result excerpt each entry was found with
        # stays in the database and leaves the served document, the injected
        # payload included. Every entry carries both keys (tweet_verifier.py;
        # 25,485 of 25,485 in production on 2026-11-10).
        "web_sources": (
            None
            if item.web_sources is None
            else [{"url": s["url"], "title": s["title"]} for s in item.web_sources]
        ),
        "timestamp_seconds": item.timestamp_seconds,
        "speculative_tag": item.speculative_tag,
        "related": related,
    }


@router.get("/news-archive/{slug}")
async def story_page(slug: str, db: Session = Depends(get_db)):
    """Full HTML page for a single news story."""
    item_id = story_id_from_slug(slug)
    item = (
        (
            story_page_query(db)
            .options(
                joinedload(NewsItem.video).joinedload(NewsVideo.channel),
                joinedload(NewsItem.site),
            )
            .filter(NewsItem.id == item_id)
            .first()
        )
        if item_id is not None
        else None
    )

    if not item:
        # A slug that still resolves to a real row was withdrawn on purpose —
        # rejected by the scorer, deduplicated, or out of period scope. Answer
        # 410 so crawlers drop it; a 404 gets re-crawled for months because it
        # reads as "maybe it comes back". Unknown ids stay 404.
        row = (
            db.query(NewsItem.post_text, NewsItem.significance)
            .filter(NewsItem.id == item_id)
            .first()
            if item_id is not None
            else None
        )
        # A story the scorer has not reached yet is not published yet: a 404
        # with a short cache, not a 410 that tells Google to drop it for good.
        pending = row is not None and row.post_text is not None and row.significance is None
        if row is not None and not pending:
            # The 410 stays (it is what makes Google drop the URL), but a
            # visitor who followed a search result gets a way on: the newest
            # stories, in the archive's own order, next to the archive search.
            newest = (
                public_stories_query(db)
                .order_by(NewsVideo.published_at.desc(), NewsItem.created_at.desc())
                .limit(GONE_PAGE_STORIES)
                .all()
            )
            return Response(
                content=render_error_html(
                    "Story",
                    410,
                    # Deliberately does not name a reason: this branch covers
                    # editorial rejection, deduplication and period scope alike,
                    # and only a minority are the medieval withdrawals.
                    "This story has been withdrawn from the archive.",
                    recovery_html=story_recovery_html(
                        [(story_slug(item.headline, item.id), item.headline) for item in newest]
                    ),
                ),
                media_type="text/html",
                status_code=410,
                headers={"Cache-Control": "public, max-age=86400"},
            )
        return Response(
            content=render_error_html("Story"),
            media_type="text/html",
            status_code=404,
            headers={"Cache-Control": "public, max-age=300"},
        )

    # Resolution is by the trailing id; a stale or mangled name part answers
    # 301 to the canonical slug, as /sites/{country}/{slug} does. The path
    # segment arrives percent-decoded, story_slug() is the decoded form too.
    canonical_slug = story_slug(item.headline, item.id)
    if slug != canonical_slug:
        return RedirectResponse(url=f"/news-archive/{canonical_slug}", status_code=301)

    payload = story_payload(item, _related_stories(db, item))
    if payload["site_curated"] and payload["site_country"]:
        comparison = site_comparison(payload["site_id"], db)
        if comparison:
            payload["site_comparison"] = {key: comparison[key] for key in ("id", "question")}
    return ssr_shell_response(
        "story.html",
        {"type": "story", **payload},
        _HTML_HEADERS,
    )
