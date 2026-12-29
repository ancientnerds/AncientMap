# SPDX-License-Identifier: AGPL-3.0-only
"""Which sites the platform shows, and when a site's public page last changed.

Scope (owner decision E4, plan docs/procedures/SITES_DB_REMEDIATION_2026-09.md 8.4):
a site outside the project's time window is flagged AND hidden platform-wide.
Migration 0020 adds ``unified_sites.scope_status`` for it:

    NULL       - never assessed. Counts as in scope: no backfill, nothing disappears.
    in_scope   - assessed and kept.
    pending    - assessment open. Still shown until someone decides.
    retired    - assessed and hidden everywhere a visitor, a crawler or a card draw
                 can reach it. The row stays (E1: no DELETE), so matching and
                 dedup still see it and never propose the site again.

``not_retired()`` is the one spelling of "shown" every public read path uses. It is
``IS DISTINCT FROM`` on purpose: ``scope_status <> 'retired'`` is NULL, not true, for
the NULL rows - i.e. for every site nobody has assessed - and would hide all of
them. tests/pipeline/test_public_sites.py evaluates the predicate in a real SQL
engine so that trap cannot come back.

Deliberately NOT filtered (a retired site must stay matchable, or it is proposed
again): pipeline/lyra/site_matcher.py and pipeline/lyra/prospector/dedup.py.

``last_change()`` is the journal-aware "last modified" of a site's public page. The
remediation writes through ``apply_remediation_change()`` (migration 0017), which does
not touch ``updated_at`` - 0 of 984 corrected sites carried a newer timestamp on
2026-09-22, so neither the sitemap lastmod nor IndexNow ever announced them. The
journal's ``applied_at`` is the timestamp of those writes; the page changed at the
later of the two.
"""

from __future__ import annotations

import re

#: The scope vocabulary migration 0020 enforces with a CHECK constraint.
SCOPE_STATUSES = ("in_scope", "retired", "pending")

#: The one status that hides a site.
RETIRED = "retired"

_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

#: A duplicate is retired with the reason ``duplicate_of:<survivor id>`` (D14). The id is
#: spelled the way Postgres prints a uuid: lower case, 36 characters, nothing after it.
_DUPLICATE_REASON = re.compile(
    r"duplicate_of:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
)


def _column(alias: str, column: str) -> str:
    if not alias:
        return column
    if not _IDENTIFIER.fullmatch(alias):
        # Callers pass literal table aliases; anything else is a programming error that
        # must not be spliced into SQL.
        raise ValueError(f"not an SQL alias: {alias!r}")
    return f"{alias}.{column}"


def not_retired(alias: str = "") -> str:
    """SQL predicate: the row is shown (``scope_status`` is not 'retired', NULL included).

    ``alias`` is the table alias of ``unified_sites`` in the calling query, or empty for
    an unaliased single-table query.
    """
    return f"{_column(alias, 'scope_status')} IS DISTINCT FROM '{RETIRED}'"


def is_retired(alias: str = "") -> str:
    """SQL predicate: the row is retired. For the paths that answer 410 or delete."""
    return f"{_column(alias, 'scope_status')} = '{RETIRED}'"


def has_indexable_description(alias: str = "") -> str:
    """Description requirement shared by the Lyra sites index and its status counter."""
    description = _column(alias, "description")
    return f"{description} IS NOT NULL AND LENGTH({description}) > 20"


#: A site of the D57 insert lane is created hidden (orchestrator decision O12, 2026-11-10):
#: ``scope_status = 'retired'`` with a ``scope_reason`` that begins with this text. It was never
#: public - no page, no dot, no card draw - and the scope lane shows it only once it holds a
#: description and a picture. No ``%``, ``_`` or quote: the text stands in a LIKE pattern.
D57_STAGED_PREFIX = "D57 staged:"
#: The insert lane's undo keeps the row retired and moves its reason from the staged one to a
#: text that begins with this (``insert_site/writer.py``): no lane works on the row any more.
#: The same rule for a LIKE pattern.
D57_UNDONE_PREFIX = "D57 insert undone"


def _retired_as(alias: str, prefix: str) -> str:
    """Two-valued on purpose (never NULL), so ``NOT (...)`` keeps a retired row whose reason is
    NULL: a reader that leaves these rows out must not lose the others with them."""
    return (
        f"({_column(alias, 'scope_status')} IS NOT DISTINCT FROM '{RETIRED}' "
        f"AND COALESCE({_column(alias, 'scope_reason')}, '') LIKE '{prefix}%')"
    )


def d57_staged(alias: str = "") -> str:
    """SQL predicate: the row is a staged D57 insert - retired with the staged reason.

    Two-valued on purpose (never NULL), so ``NOT (d57_staged())`` keeps a retired row whose
    reason is NULL: a reader that leaves the staged rows out must not lose the others with them.
    """
    return _retired_as(alias, D57_STAGED_PREFIX)


def d57_undone(alias: str = "") -> str:
    """SQL predicate: the row is a D57 insert that was undone - retired with the undo's reason.
    Two-valued like ``d57_staged()``."""
    return _retired_as(alias, D57_UNDONE_PREFIX)


def duplicate_survivor_id(scope_reason: str | None) -> str | None:
    """The survivor id of a ``duplicate_of:<uuid>`` retirement reason, else None.

    Any other reason (out of the time window, a collective entity, free text) and a
    malformed id give None: the page of such a site has no twin to point at.
    """
    match = _DUPLICATE_REASON.fullmatch(scope_reason or "")
    return match.group(1) if match else None


def curated_page(alias: str = "") -> str:
    """SQL predicate: the row has a crawlable page at /sites/{country}/{slug}.

    An Ancient Nerds Original with a country, not retired. The SSR routes serve exactly
    these pages, so the sitemap, IndexNow, the country hubs and the homepage hub list must
    use exactly this rule - a mismatch advertises URLs that answer 404/410 or never
    announces pages that exist.
    """
    country = _column(alias, "country")
    return (
        f"{_column(alias, 'source_id')} = 'ancient_nerds' "
        f"AND {country} IS NOT NULL AND {country} != '' AND {not_retired(alias)}"
    )


#: The columns the site's public page reads, per table: a journalled write of one of them
#: changes the page (the SSR detail route api/routes/sites_html.py, rendered by
#: src/pages/SitePage.tsx; tests/api/test_sitemap_lastmod.py derives the same lists from
#: the route's own queries).
#:
#: - ``unified_sites``: the Phase-4/5 design (entry [6], production_write, COLUMNS) names
#:   description, raw_data, name, country, site_type and period_start; period_name,
#:   period_end, lat, lon, source_url and parent_site_id are rendered on the same page,
#:   and later lanes journal some of them (period_name: 220 rows, lat/lon: 9, read
#:   2026-09-23).
#: - ``card_stats``: the page's Wikipedia link and its language, and - since lane WB (owner
#:   decision O10, 2026-09-26) - ``card_description``: the card itself never appears on the
#:   page, but the page shows the AI footnote while a teaser provenance hashes the live card
#:   (``pipeline.utils.card_provenance``), so lane WB's card write changes the page. It counts
#:   only as lane WB writes it (``PAGE_COLUMN_STAMPS``): the earlier card writes - the P5
#:   sitting, the card-stats waves - changed no byte of the page when they were made, and
#:   counting them would move the date of those pages once, on the deploy of lane WB. Lane WB
#:   writes the provenance (``raw_data``) of the same sites in the same step, so the card
#:   column adds no page to what the hourly IndexNow cycle announces for that step.
#: - ``wiki_images`` (orchestrator decision D6, 2026-09-23): the page shows one image - the
#:   hero, else the lead, else the first by sort order, never an excluded one - so a write
#:   of a column that chooses it (a hero change) or of one it renders of it (file, author,
#:   licence, Commons link, size) changes the page. The image lanes journal is_hero,
#:   is_excluded, filename, author, commons_page_url, width and height
#:   (gallery_audit/chunk_writer.WRITABLE). A rendered column counts for every image of
#:   the site, not only the one shown - the journal does not say which image the page
#:   showed at the time, and announcing a page whose gallery changed behind its hero is
#:   the cheaper error than missing a hero change.
#:
#: Not counted: any column the page does not show (``geom``, which the coordinate lane
#: writes beside lat/lon; ``thumbnail_url``, the country hub's fallback for a site with
#: no downloaded hero; the image lanes' image_kind, author_url, original_url and
#: file_size_bytes; the card game's stats).
PAGE_COLUMNS: dict[str, tuple[str, ...]] = {
    "unified_sites": (
        "description",
        "raw_data",
        "name",
        "country",
        "site_type",
        "period_start",
        "period_end",
        "period_name",
        "lat",
        "lon",
        "source_url",
        "parent_site_id",
    ),
    "card_stats": ("best_wiki_url", "source_language", "card_description"),
    "wiki_images": (
        "is_hero",
        "is_excluded",
        "is_lead",
        "sort_order",
        "filename",
        "author",
        "license",
        "license_url",
        "commons_page_url",
        "width",
        "height",
    ),
}


#: Page columns that count only for the journal stamps given (``LIKE`` patterns): lane WB's
#: card writes and their reversals (``wb-teaser-card-sNNN``, ``wb-teaser-card-sNNN-rollback``).
PAGE_COLUMN_STAMPS: dict[tuple[str, str], str] = {
    ("card_stats", "card_description"): "wb-teaser-card-%",
}


def _page_write(table: str, columns: tuple[str, ...]) -> str:
    listed = ", ".join(
        "'" + column + "'" for column in columns if (table, column) not in PAGE_COLUMN_STAMPS
    )
    return f"(table_name = '{table}' AND column_name IN ({listed}))"


def _stamped_page_write(table: str, column: str, stamp_like: str) -> str:
    return (
        f"(table_name = '{table}' AND column_name = '{column}' AND run_stamp LIKE '{stamp_like}')"
    )


_PAGE_WRITE = " OR ".join(_page_write(table, columns) for table, columns in PAGE_COLUMNS.items())
_STAMPED_PAGE_WRITE = " OR ".join(
    _stamped_page_write(table, column, stamp_like)
    for (table, column), stamp_like in PAGE_COLUMN_STAMPS.items()
)

#: LEFT JOIN target: the newest journal write per site that changed its page. Joined as
#: ``jlast``; the grouped subquery reads the journal once (6,572 rows on 2026-09-22)
#: instead of one lookup per site.
JOURNAL_LAST_WRITE = (
    "(SELECT site_id_ref, MAX(applied_at AT TIME ZONE 'UTC') AS applied_at "
    "FROM remediation_change_log WHERE site_id_ref IS NOT NULL "
    f"AND ({_PAGE_WRITE} OR {_STAMPED_PAGE_WRITE}) "
    "GROUP BY site_id_ref)"
)


def journal_join(alias: str) -> str:
    """``LEFT JOIN`` clause that makes ``jlast.applied_at`` available for ``alias``."""
    return f"LEFT JOIN {JOURNAL_LAST_WRITE} jlast ON jlast.site_id_ref = {_column(alias, 'id')}"


def last_change(alias: str = "") -> str:
    """SQL expression: when the site's page last changed. Needs ``journal_join(alias)``.

    ``GREATEST`` ignores NULLs, so a site without a journal row keeps its own
    timestamp. ``applied_at`` is timestamptz and ``updated_at`` is a naive UTC
    timestamp (the database runs in Etc/UTC); the join converts the journal side to
    naive UTC so the result stays comparable with the naive datetimes the sitemap
    compares it to.
    """
    own = f"COALESCE({_column(alias, 'updated_at')}, {_column(alias, 'created_at')})"
    return f"GREATEST({own}, jlast.applied_at)"
