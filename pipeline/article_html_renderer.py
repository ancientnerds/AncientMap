"""
HTML rendering utilities for SEO-friendly article and news pages.

Converts NewsArticle DB records into full HTML pages with schema markup,
proper meta tags, and styling matching the site's dark theme.
"""

import os
import re
from collections.abc import Mapping
from datetime import datetime
from html import escape, unescape

import markdown  # noqa: I001 — third-party, separated intentionally
import nh3

# Slug helpers and BASE_URL live in pipeline.utils.slugs (no third-party
# imports) so the Lyra container can use them without markdown/nh3.
from pipeline.lyra.theo_image_captions import clean_gallery_alt
from pipeline.utils.slugs import BASE_URL, slugify

# Mirrored in ancient-nerds-map/src/constants/brand.ts — the React pages need
# the same value and cannot import from Python. Since the react-ssr cutover
# no Python renderer emits this link anymore; it stays here as the redirect
# target of the funnel route (api/routes/goto.py), which 302s every
# /goto/discord?src=... click to it after logging the source.
DISCORD_INVITE_URL = "https://discord.gg/8bAjKKCue4"


def _sanitize_html(html: str) -> str:
    """Allowlist-sanitize Markdown output (nh3/ammonia).

    Replaces the old regex blocklist, which was bypassable: it only stripped
    *quoted* event handlers, so `<img src=x onerror=alert(1)>`,
    `<svg onload=...>`, `<details ontoggle=...>` and `javascript:` hrefs all
    passed through into public pages (audit 2026-08-05). Runs BEFORE
    external_links_new_tab so the added target/rel attributes survive.
    """
    return nh3.clean(html)


_A_TAG_RE = re.compile(r"<a\s+[^>]*>")
_EXT_HREF_RE = re.compile(r'href="https?://(?!(?:www\.)?ancientnerds\.com)')


def external_links_new_tab(html: str) -> str:
    """Make external links open in a new tab; internal links stay in-tab."""

    def fix(m: re.Match) -> str:
        tag = m.group(0)
        if not _EXT_HREF_RE.search(tag) or "target=" in tag:
            return tag
        attrs = (
            ' target="_blank"' if "rel=" in tag else ' target="_blank" rel="noopener noreferrer"'
        )
        return tag[:-1] + attrs + ">"

    return _A_TAG_RE.sub(fix, html)


# Shared CSS for all rendered pages (dark theme matching main site)
_SHARED_CSS = """
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
        background: #0a1a1f; color: #d0d0d0;
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
        line-height: 1.7; font-size: 17px;
    }
    a { color: #c02023; text-decoration: none; }
    a:hover { text-decoration: underline; }

    /* Navigation */
    .nav {
        background: #0d2229; border-bottom: 1px solid #1a3a44;
        padding: 14px 24px; display: flex; align-items: center;
        gap: 24px; flex-wrap: wrap;
    }
    .nav-brand {
        font-family: 'Orbitron', monospace; font-weight: 700;
        font-size: 18px; color: #c02023; letter-spacing: 1px;
    }
    .nav a { color: #a0b0b8; font-size: 14px; }
    .nav a:hover { color: #fff; text-decoration: none; }

    /* Main content area */
    .container { max-width: 800px; margin: 0 auto; padding: 40px 24px 80px; }
    .wide-container { max-width: 1000px; margin: 0 auto; padding: 40px 24px 80px; }

    /* Headings */
    h1, h2, h3, h4 { font-family: 'Cormorant Garamond', Georgia, serif; color: #fff; }
    h1 { font-size: 2.4em; line-height: 1.2; margin-bottom: 16px; }
    h2 { font-size: 1.8em; margin-top: 40px; margin-bottom: 12px; border-bottom: 1px solid #1a3a44; padding-bottom: 8px; }
    h3 { font-size: 1.4em; margin-top: 28px; margin-bottom: 8px; }

    /* Article body */
    .article-body p { margin-bottom: 16px; }
    .article-body ul, .article-body ol { margin: 12px 0 16px 24px; }
    .article-body li { margin-bottom: 6px; }
    .article-body blockquote {
        border-left: 3px solid #c02023; padding: 12px 20px;
        margin: 16px 0; background: #0d2229; border-radius: 0 6px 6px 0;
        font-style: italic; color: #b0b0b0;
    }
    .article-body code { background: #132830; padding: 2px 6px; border-radius: 3px; font-size: 0.9em; }
    .article-body strong { color: #e8e8e8; }

    /* Meta info */
    .meta { color: #708890; font-size: 14px; margin-bottom: 32px; }
    .meta time { color: #90a8b0; }

    /* Article cards (listing page) */
    .article-card {
        background: #0d2229; border: 1px solid #1a3a44; border-radius: 8px;
        padding: 24px; margin-bottom: 20px; transition: border-color 0.2s;
    }
    .article-card:hover { border-color: #c02023; }
    .article-card h2 { font-size: 1.5em; margin: 0 0 8px; border: none; padding: 0; }
    .article-card .meta { margin-bottom: 12px; }
    .article-card p { color: #b0b0b0; margin-bottom: 12px; }
    .article-card .read-more { font-weight: 500; }

    /* News archive items */
    .news-date-group { margin-top: 36px; }
    .news-date-group h2 { font-size: 1.3em; color: #90a8b0; }
    .news-item {
        background: #0d2229; border: 1px solid #1a3a44; border-radius: 8px;
        padding: 20px; margin-bottom: 14px;
    }
    .news-item h3 { font-size: 1.15em; margin: 0 0 6px; }
    .news-item .summary { color: #b0b0b0; margin-bottom: 10px; }
    .news-item .facts { margin: 8px 0 10px 18px; font-size: 0.95em; }
    .news-item .facts li { color: #90a8b0; margin-bottom: 4px; }
    .news-item .site-tag {
        display: inline-block; background: #132830; color: #c02023;
        padding: 2px 10px; border-radius: 12px; font-size: 13px; margin-right: 8px;
    }
    .news-item .source-link { font-size: 13px; color: #708890; }

    /* Copy link button */
    .copy-link-btn {
        background: #1a3a44; color: #c02023; border: 1px solid #2a4a54;
        padding: 2px 10px; border-radius: 4px; font-size: 13px;
        cursor: pointer; font-family: inherit; vertical-align: middle;
    }
    .copy-link-btn:hover { background: #2a4a54; }
    .copy-ok { display: none; color: #4a9; font-size: 13px; margin-left: 4px; }

    /* Footer */
    .footer {
        border-top: 1px solid #1a3a44; padding: 24px;
        text-align: center; color: #506870; font-size: 13px; margin-top: 40px;
    }

    /* Pagination */
    .pagination {
        display: flex; justify-content: center; gap: 24px;
        margin-top: 40px; font-size: 15px;
    }
    .pagination .page-info { color: #708890; }

    /* Responsive */
    @media (max-width: 600px) {
        h1 { font-size: 1.8em; }
        .container, .wide-container { padding: 24px 16px 60px; }
    }
"""


# A paragraph that contains nothing but an image — how Markdown renders a
# standalone ![alt](src). Anything else (an image inside a sentence) is left
# alone.
_IMG_ONLY_PARA_RE = re.compile(r"<p>\s*(<img\b[^>]*/?>)\s*</p>")
_ALT_RE = re.compile(r'\balt="([^"]*)"')
# Pipeline screenshots are named {video_id}_{offset_seconds}.ext — the
# convention the exporter writes and ArticlesPage documents. It is the only
# thing that ties a frame back to its source, so it is worth reading.
_SCREENSHOT_RE = re.compile(r"/data/news/screenshots/([A-Za-z0-9_-]{11})_(\d+)\.")


def _figure_with_caption(html: str) -> str:
    """
    Wrap standalone images in <figure> and give them a caption.

    Journal bodies rendered bare <img> inside a <p>: no caption, no credit,
    and at their intrinsic width they broke 560px out of a 720px text column
    (measured on the live page, 2026-08-21). The caption is the alt text the
    writer already provides; for pipeline screenshots a link back to the exact
    frame is appended, so a reader can check what they are looking at.

    Runs AFTER sanitizing: the substrings moved here are already clean, and
    the added link is built from a regex-validated video id, never from raw
    input.
    """

    def wrap(match: re.Match) -> str:
        img = match.group(1)
        alt_match = _ALT_RE.search(img)
        # The alt value is safe INSIDE an attribute but not as element content:
        # nh3 leaves "<script>" unescaped in an attribute (inert there), and an
        # alt like `<img src=x onerror=alert(1)` carries no ">" at all, so it
        # would survive the regex and become live markup in the caption.
        # Unescape first, then escape for text — escaping twice would print
        # "&quot;" at the reader.
        alt = ""
        if alt_match:
            alt = clean_gallery_alt(unescape(alt_match.group(1)))
            # The `gallery:<hash>|verified:<yes|no>|` prefix is machine data. It
            # is stripped from the attribute too, not only from the caption: a
            # screen reader would otherwise read the hash out loud.
            img = _ALT_RE.sub(f'alt="{escape(alt, quote=True)}"', img, count=1)
            alt = escape(alt)
        shot = _SCREENSHOT_RE.search(img)
        credit = ""
        if shot:
            video_id, offset = shot.group(1), shot.group(2)
            url = f"https://www.youtube.com/watch?v={video_id}&t={offset}s"
            credit = (
                f'<a href="{url}" target="_blank" rel="noopener noreferrer">'
                "Video frame · watch the source</a>"
            )
        if not alt and not credit:
            return f"<figure class='article-figure'>{img}</figure>"
        separator = " · " if alt and credit else ""
        caption = f"{alt}{separator}{credit}"
        return (
            f'<figure class="article-figure">{img}'
            f'<figcaption class="article-figcaption">{caption}</figcaption></figure>'
        )

    return _IMG_ONLY_PARA_RE.sub(wrap, html)


_HEADING_RE = re.compile(r"<(h2|h3)>(.*?)</\1>", re.DOTALL)


def _heading_anchors(html: str) -> str:
    """
    Give h2/h3 an id so a table of contents can link to them.

    Python-Markdown's toc extension writes ids, but nh3 drops the attribute:
    id is not on its allowlist. Rather than widen the sanitizer for every
    element, the anchors are added back here, after sanitizing, from the
    heading's own text — the same slugify the rest of the app uses, so the
    frontend can rebuild the same targets.
    """

    def anchor(match: re.Match) -> str:
        tag, inner = match.group(1), match.group(2)
        text = re.sub(r"<[^>]+>", "", inner).strip()
        slug = slugify(unescape(text))
        if not slug:
            return match.group(0)
        return f'<{tag} id="{escape(slug)}">{inner}</{tag}>'

    return _HEADING_RE.sub(anchor, html)


# --- Journal citations -------------------------------------------------------
# A journal issue cites its sources inline: [6] for a web source, [V2] for a
# video. The standalone SPA reader turned those into links in the browser
# (enrichCitations / makeArticleComponents in
# ancient-nerds-map/src/pages/ArticlesPage.tsx), so the canonical page
# /articles/{slug} — the one a crawler and a reader without JavaScript see —
# carried them as plain text. These three mirror that reader: same marker, same
# class, same link text, so both render the same anchors.
# _format_all_sources writes one link per line. Its last closing parenthesis
# ends the link, earlier ones belong to the URL (e.g. Wikipedia titles).
_JOURNAL_SOURCE_RE = re.compile(r"^(\d+)\.\s+\[.*?\]\((https?://\S+)\)", re.MULTILINE)
_JOURNAL_CITE_RE = re.compile(r"(?<!\[)\[(V?\d+)\](?!\()")
#: "[6, 7]" and "[6 7]": a group of numbers in one pair of brackets.
_JOURNAL_CITE_GROUP_RE = re.compile(r"\[(\d+(?:[,\s]+\d+)+)\]")
_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
_TAG_NAME_RE = re.compile(r"^</?([a-zA-Z][\w-]*)")
#: No citation is looked for inside these: a marker there belongs to a code
#: sample or to a link that exists already.
_NO_CITATION_TAGS = frozenset({"a", "code", "pre", "script", "style"})
#: Where a citation without a source of its own points: the issue's source list.
JOURNAL_CITATION_FALLBACK_HREF = "#sources"


def parse_web_citations(markdown_text: str) -> dict[int, str]:
    """The issue's web sources: citation number -> URL.

    The "N. [title](url)" lines of the source list, the same lines
    `parseWebCitations` reads in the reader.
    """
    return {int(number): url for number, url in _JOURNAL_SOURCE_RE.findall(markdown_text or "")}


def normalize_citation_markers(markdown_text: str) -> str:
    """Every number of a grouped marker on its own: "[6, 7]" becomes "[6] [7]",
    "[3][5]" becomes "[3] [5]".

    The reader did this in the browser. On the canonical page it has to happen
    before the Markdown runs, or the grouped marker survives as one link that
    names two sources.
    """
    text = _JOURNAL_CITE_GROUP_RE.sub(
        lambda match: " ".join(f"[{n}]" for n in re.findall(r"\d+", match.group(0))),
        markdown_text or "",
    )
    return text.replace("][", "] [")


def _citation_link(key: str, web_cites: Mapping[int, str]) -> str:
    """One marker's link. A video citation has no URL of its own: it points at
    the source list, where the hover card finds it."""
    video = key.startswith("V")
    href = JOURNAL_CITATION_FALLBACK_HREF if video else web_cites.get(int(key), "")
    if not href:
        href = JOURNAL_CITATION_FALLBACK_HREF
    target = "" if video else ' target="_blank" rel="noopener noreferrer"'
    return (
        f'<a class="article-citation-link" data-citation="{escape(key)}" '
        f'href="{escape(href)}"{target}>[{escape(key)}]</a>'
    )


def journal_citation_anchors(html: str, web_cites: Mapping[int, str]) -> str:
    """Turn the journal's "[N]" / "[VN]" markers into links in served HTML.

    Runs after the sanitizer, like `_heading_anchors`: nh3 keeps no `data-*`
    attribute, so the anchors are injected here from the text that survived it.
    The reader binds the hover card to `data-citation` on the client.

    Only text is rewritten, and never inside a link, a code sample or a script:
    a marker in those is part of what it says, not a citation.
    """
    out: list[str] = []
    inside = 0
    for part in _TAG_SPLIT_RE.split(html):
        if part.startswith("<") and part.endswith(">"):
            match = _TAG_NAME_RE.match(part)
            name = match.group(1).lower() if match else ""
            if name in _NO_CITATION_TAGS:
                if part.startswith("</"):
                    inside = max(0, inside - 1)
                elif not part.endswith("/>"):
                    inside += 1
            out.append(part)
        elif inside:
            out.append(part)
        else:
            out.append(_JOURNAL_CITE_RE.sub(lambda m: _citation_link(m.group(1), web_cites), part))
    return "".join(out)


_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\((\S+?)\)")
#: A headline word must be LONGER than this to count ("the", "week" must not
#: match every alt text). Same bound the SPA listing used: w.length > 4.
_TITLE_WORD_MIN_LEN = 4


def journal_thumbnail(content_md: str, title: str) -> str | None:
    """
    The picture that stands for one journal issue on /articles/.

    Journals have no thumbnail column: the pipeline writes the screenshots
    into the body markdown. Same rule the SPA listing used to apply in the
    browser (firstImageUrl) — the first image whose alt text shares a word
    with the headline, else the first image at all — so the hub shows the
    journal's own lead picture instead of whatever came first in the text.
    """
    title_words = [w for w in title.lower().split() if len(w) > _TITLE_WORD_MIN_LEN]
    first: str | None = None
    best: str | None = None
    best_score = 0
    for alt, url in _MD_IMAGE_RE.findall(content_md or ""):
        if first is None:
            first = url
        alt = alt.lower()
        score = sum(1 for word in title_words if word in alt)
        if score > best_score:
            best, best_score = url, score
    return best or first


def reading_minutes(content_md: str) -> int:
    """Minutes for a journal, at the 200-words-a-minute rate the SPA used."""
    return max(1, -(-len((content_md or "").split()) // 200))


def markdown_to_html(content_md: str, *, toc: bool = True) -> str:
    """
    Markdown -> sanitized HTML with external links opened in a new tab.

    Single definition: article pages, research papers, Medium copies and
    the SEO fragments all render markdown the same way, so a sanitizer
    change cannot apply to some pages and miss others.
    """
    extensions = ["extra", "smarty", "toc"] if toc else ["extra", "smarty"]
    md = markdown.Markdown(extensions=extensions)
    html = _sanitize_html(md.convert(content_md))
    return _heading_anchors(_figure_with_caption(external_links_new_tab(html)))


def _nav_html() -> str:
    """Shared navigation header."""
    return """
    <nav class="nav">
        <a href="/" class="nav-brand">ANCIENT NERDS</a>
        <a href="/globe.html">Globe</a>
        <a href="/news.html">News</a>
        <a href="/articles/">Journal</a>
        <a href="/news-archive/">News Archive</a>
        <a href="/research/">Research</a>
        <a href="/sites/">Sites</a>
        <a href="/radar.html">Radar</a>
    </nav>"""


def _footer_html() -> str:
    """Shared footer."""
    return """
    <footer class="footer">
        <p>&copy; 2024-2026 Ancient Nerds &mdash;
        <a href="/">Home</a> &middot;
        <a href="/globe.html">Interactive Globe</a> &middot;
        <a href="/articles/">Journal</a> &middot;
        <a href="/news-archive/">News Archive</a> &middot;
        <a href="/research/">Research Papers</a> &middot;
        <a href="/sites/">Browse Sites</a> &middot;
        <a href="/api.html">API</a></p>
    </footer>"""


# Art. 50(4) EU AI Act: visible disclosure on every AI-generated content page.
# The data attribute doubles as a lightweight machine-readable marker.
AI_NOTICE_HTML = (
    '<p class="ai-notice" data-ai-generated="true" '
    'style="border:1px solid rgba(176,141,87,.45);background:rgba(176,141,87,.1);'
    'padding:8px 12px;border-radius:6px;font-size:.85em;">'
    "AI-generated text: the text on this page was produced automatically by an AI "
    "system. Images are from the original sources, not AI-generated. "
    "Always verify with the original sources.</p>"
)


def render_medium_copy_html(
    title: str,
    content_md: str,
    canonical_url: str,
    extra_footer_html: str = "",
) -> str:
    """Render a clean, light-themed page for copying into Medium's editor."""
    md = markdown.Markdown(extensions=["extra", "smarty"])
    body_html = external_links_new_tab(_sanitize_html(md.convert(content_md)))
    canonical = canonical_url
    e_title = escape(title)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Copy for Medium: {e_title}</title>
    <meta name="robots" content="noindex">
    <style>
        * {{ margin: 0; padding: 0; box-sizing: border-box; }}
        body {{ background: #f8f8f8; color: #333; font-family: Georgia, serif; line-height: 1.8; font-size: 18px; }}
        .toolbar {{
            position: sticky; top: 0; z-index: 10;
            background: #1a1a2e; color: #fff; padding: 14px 24px;
            display: flex; align-items: center; gap: 16px; flex-wrap: wrap;
        }}
        .toolbar h2 {{ font-size: 15px; font-family: sans-serif; font-weight: 400; opacity: 0.7; }}
        .toolbar button {{
            background: #c02023; color: #fff; border: none; padding: 8px 20px;
            border-radius: 4px; font-size: 14px; cursor: pointer; font-family: sans-serif;
        }}
        .toolbar button:hover {{ background: #e02525; }}
        .toolbar .canonical {{
            font-family: monospace; font-size: 13px; background: #2a2a4a;
            padding: 6px 12px; border-radius: 4px; user-select: all; color: #8f8;
        }}
        .toolbar .status {{ font-size: 13px; font-family: sans-serif; color: #8f8; display: none; }}
        #article {{ max-width: 720px; margin: 40px auto; padding: 0 24px 80px; }}
        #article h1 {{ font-size: 2.2em; margin-bottom: 12px; color: #111; }}
        #article h2 {{ font-size: 1.6em; margin-top: 36px; margin-bottom: 10px; color: #222; }}
        #article h3 {{ font-size: 1.3em; margin-top: 28px; margin-bottom: 8px; color: #333; }}
        #article p {{ margin-bottom: 16px; }}
        #article ul, #article ol {{ margin: 12px 0 16px 28px; }}
        #article li {{ margin-bottom: 6px; }}
        #article blockquote {{
            border-left: 3px solid #c02023; padding: 12px 20px;
            margin: 16px 0; background: #f0f0f0; font-style: italic; color: #555;
        }}
        #article strong {{ color: #111; }}
        #article a {{ color: #c02023; }}
        #article hr {{ border: none; border-top: 1px solid #ddd; margin: 32px 0; }}
        .note {{
            max-width: 720px; margin: 0 auto 20px; padding: 0 24px;
            font-family: sans-serif; font-size: 13px; color: #888;
        }}
    </style>
</head>
<body>
    <div class="toolbar">
        <h2>Copy for Medium</h2>
        <button onclick="selectAndCopy()">Select All &amp; Copy</button>
        <span class="canonical">{canonical}</span>
        <span class="status" id="status">Copied!</span>
    </div>
    <p class="note">
        1. Click "Select All &amp; Copy" above &nbsp; 2. Open Medium &rarr; New Story &nbsp;
        3. Paste (Ctrl+V) &nbsp; 4. After publishing, set canonical URL to the green URL above
    </p>
    <div id="article">
        <h1>{e_title}</h1>
        {body_html}
        <hr>
        <p><em>Originally published on <a href="{canonical}">Ancient Nerds</a>
        &mdash; explore 750,000+ archaeological sites on our
        <a href="{BASE_URL}/globe.html">interactive 3D globe</a>.</em></p>
        {extra_footer_html}
    </div>
    <script>
    function selectAndCopy() {{
        const el = document.getElementById('article');
        const range = document.createRange();
        range.selectNodeContents(el);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
        document.execCommand('copy');
        const status = document.getElementById('status');
        status.style.display = 'inline';
        setTimeout(() => status.style.display = 'none', 2000);
    }}
    </script>
</body>
</html>"""


#: Form styling shared by the 404 feedback box and the 410 archive search
#: (story_recovery_html): one definition, so the two cannot drift apart.
_NF_FORM_CSS = """
        .nf-feedback { margin: 32px auto 0; max-width: 420px; text-align: left; padding: 14px 16px 16px; border: 1px solid rgba(0,204,102,0.35); border-left: 3px solid #00cc66; background: rgba(0,0,0,0.55); }
        .nf-feedback label { display: block; margin-bottom: 10px; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem; letter-spacing: 0.08em; text-transform: uppercase; color: #00cc66; }
        .nf-feedback-row { display: flex; flex-direction: column; gap: 10px; }
        .nf-feedback input { min-height: 44px; padding: 0 12px; background: #060604; color: #e8e8e0; border: 1px solid #333; border-radius: 3px; font: inherit; font-size: 1rem; }
        .nf-feedback input:focus { border-color: #ff2a2a; outline: none; }
        .nf-feedback button { min-height: 44px; padding: 0 18px; background: #000; color: #ff2a2a; border: 2px solid #bb0a0a; border-radius: 3px; font-family: 'JetBrains Mono', monospace; font-size: 0.85rem; letter-spacing: 0.08em; text-transform: uppercase; cursor: pointer; }
        .nf-feedback button:hover { background: #bb0a0a; color: #000; }
        .nf-feedback-thanks { margin-top: 32px; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem; letter-spacing: 0.06em; text-transform: uppercase; color: #00cc66; }
        @media (min-width: 480px) { .nf-feedback-row { flex-direction: row; } .nf-feedback input { flex: 1; } }
"""


#: The 404 page's two signals, both through the tracker tag when it is present:
#: a `not_found` event on every view (path + referrer host — the dashboard's
#: "Toter Link" list, pipeline.umami_db.SQL_NOT_FOUND) and the micro-feedback
#: `feedback` event of src/analytics (prompt not_found) when someone types.
_NOT_FOUND_FEEDBACK = (
    """<form class="nf-feedback" onsubmit="return anFeedback(this)">
        <label for="nf-q">What were you looking for?</label>
        <div class="nf-feedback-row">
            <input id="nf-q" name="q" type="text" maxlength="100" autocomplete="off" placeholder="A site, a story, a place…">
            <button type="submit">Send</button>
        </div>
    </form>
    <style>
"""
    + _NF_FORM_CSS.strip("\n")
    + """
    </style>
    <script>
        window.addEventListener('load', function () {
            if (window.umami) window.umami.track('not_found', {path: location.pathname, referrer: document.referrer.split('/')[2] || ''});
        });
        function anFeedback(f) {
            var t = (f.q.value || '').replace(/\\s+/g, ' ').trim().slice(0, 100);
            if (t && window.umami) window.umami.track('feedback', {prompt:'not_found', text:t, page:'other'});
            var p = document.createElement('p'); p.className = 'nf-feedback-thanks'; p.textContent = 'Thanks — noted.';
            f.replaceWith(p);
            return false;
        }
    </script>"""
)


def analytics_tag() -> str:
    """The Umami tracker tag, identical to what vite.config.ts (analyticsTag)
    puts into every built entry; empty when the deploy names no website id,
    so local runs and dev stay untracked. data-do-not-track honours the
    browser's DNT signal."""
    website_id = os.environ.get("VITE_UMAMI_WEBSITE_ID", "").strip()
    if not website_id:
        return ""
    return (
        f'<script defer src="/pulse.js" data-website-id="{escape(website_id)}" '
        'data-do-not-track="true"></script>'
    )


def story_recovery_html(latest: list[tuple[str, str]]) -> str:
    """Ways out of a withdrawn story's 410 page: the archive search, the
    newest stories and the globe.

    The 410 itself stays — it is what makes Google drop the URL. But 12 % of all
    story views and 24 % of the Google clicks on story pages (measured
    2026-10-01) ended on that page, and a visitor who followed a search result
    got three generic links. The search is a plain GET form: /news-archive/?q=
    is server-rendered and needs no JS. `latest` is (slug, headline) pairs; a
    href needs no percent-encoding, the browser encodes it (see encode_path).
    """
    stories = "".join(
        f'<li><a href="/news-archive/{escape(slug)}">{escape(headline)}</a></li>'
        for slug, headline in latest
    )
    newest = (
        f'<h2 class="nf-latest-title">Latest stories</h2><ul class="nf-latest">{stories}</ul>'
        if latest
        else ""
    )
    return f"""<form class="nf-feedback" action="/news-archive/" method="get" role="search">
        <label for="nf-search">Search the story archive</label>
        <div class="nf-feedback-row">
            <input id="nf-search" name="q" type="search" maxlength="100" autocomplete="off" placeholder="A site, a story, a place…">
            <button type="submit">Search</button>
        </div>
    </form>
    {newest}
    <p><a class="nf-globe" href="/globe.html">Explore the interactive globe</a></p>
    <style>{_NF_FORM_CSS}
        .nf-latest-title {{ margin: 32px 0 10px; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem; letter-spacing: 0.08em; text-transform: uppercase; color: #00cc66; }}
        .nf-latest {{ list-style: none; margin: 0 auto; padding: 0; max-width: 420px; text-align: left; }}
        .nf-latest li {{ padding: 8px 0; border-bottom: 1px solid rgba(0,204,102,0.2); }}
        .nf-globe {{ display: inline-block; margin-top: 28px; }}
    </style>"""


def render_error_html(
    what: str = "Page", code: int = 404, detail: str | None = None, recovery_html: str = ""
) -> str:
    """Render a styled error page.

    404 means "we have no such thing". 410 means "we had it and withdrew it on
    purpose" — Google drops a 410 from the index far faster than a 404, which it
    re-checks for months on the assumption the page might come back.

    `recovery_html` is finished, already-escaped markup shown under the links
    (a 410 story page passes story_recovery_html); empty leaves the page as it
    was.
    """
    what = escape(what)
    headline = "Not Found" if code == 404 else "No Longer Available"
    body = escape(detail) if detail else f"{what} not found."
    # Only a 404 is worth a question: on a 410 we withdrew the thing on purpose.
    feedback = _NOT_FOUND_FEEDBACK if code == 404 else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{what} {headline} | Ancient Nerds</title>
    <meta name="robots" content="noindex">
    <link rel="icon" type="image/svg+xml" href="/favicon.svg">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;600&family=Orbitron:wght@700&family=Inter:wght@400;500&display=swap" rel="stylesheet">
    <style>{_SHARED_CSS}</style>
    {analytics_tag()}
</head>
<body>
    {_nav_html()}
    <main class="container" style="text-align:center; padding-top: 80px;">
        <h1 style="font-size: 3em; color: #c02023;">{code}</h1>
        <p style="font-size: 1.2em; margin: 20px 0;">{body}</p>
        <p><a href="/articles/">Browse all articles</a> &middot; <a href="/news-archive/">News archive</a> &middot; <a href="/">Home</a></p>
        {feedback}{recovery_html}
    </main>
    {_footer_html()}
</body>
</html>"""
