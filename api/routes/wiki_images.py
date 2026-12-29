"""Wiki images API — hero management and local image cache."""

import logging
from io import BytesIO
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from api.cache import cache_delete_pattern
from api.services.jwt_auth import require_founder
from pipeline.database import DiscordUser, affected_rows, get_db
from pipeline.utils.public_sites import is_retired

logger = logging.getLogger(__name__)
router = APIRouter()

IMAGE_DIR = Path("/app/public/data/images/wiki")
#: The widest hero this endpoint writes. 800 until 2026-09-23: every hero set here arrived as an
#: 800 px file while the pages that show it (the detail page's LCP image, og:image, the hub) want
#: 1600x900 - the same cap the downloader's LOCAL_MAX_WIDTH now applies to every new file. A
#: narrower source is kept at its own width: an upscale adds pixels, not detail.
HERO_WIDTH = 1600
WEBP_QUALITY = 82
#: The trees of small copies beside IMAGE_DIR (pipeline/wiki_thumbs.py THUMB_DIR, HERO_DIR).
DERIVED_TREES = ("wiki-thumbs", "wiki-800")

#: The image's site is not retired (E4, migration 0020): a retired site shows no images,
#: as in the public API (public_v1, /sites/{id}/images). Concatenated, never formatted in.
_SITE_NOT_RETIRED = (
    "NOT EXISTS (SELECT 1 FROM unified_sites us "
    "WHERE us.id = wiki_images.site_id AND " + is_retired("us") + ")"
)
_VISIBLE_IMAGE = "(is_excluded = false OR is_excluded IS NULL) AND " + _SITE_NOT_RETIRED
_EXCLUDED_IMAGE = "This image is excluded for this site"

#: The file name set_hero gives an external hero it replaces. hero.webp was its only local file
#: and holds the new picture now, so the row is hidden like a removed image. Unlike one it can
#: become the hero again. remove_image takes the name away.
_REPLACED_HERO = "'replaced-hero'"
#: The images a founder may set as the hero: every one nobody removed. A hidden row that still
#: is the hero was not removed either, because remove_image clears is_hero.
SELECTABLE_HERO = (
    "(wiki_images.is_excluded IS NOT TRUE OR wiki_images.is_hero "
    "OR wiki_images.filename = " + _REPLACED_HERO + ")"
)

_HERO_STATUS_SQL = text(
    "SELECT DISTINCT ON (site_id) site_id::text, original_url, commons_page_url, filename "
    "FROM wiki_images WHERE is_hero = true AND " + _VISIBLE_IMAGE + " "
    "ORDER BY site_id, created_at DESC"
)

_SITE_IMAGES_SQL = text(
    "SELECT filename, original_url, commons_page_url, author, author_url, license, "
    "license_url, title, is_hero, is_lead, sort_order, source_type, width, height, site_id "
    "FROM wiki_images "
    "WHERE site_id = :site_id AND " + _VISIBLE_IMAGE + " "
    "ORDER BY is_hero DESC, is_lead DESC, sort_order"
)


class SetHeroRequest(BaseModel):
    image_url: str
    attribution_url: str


def render_hero_webp(image_bytes: bytes) -> tuple[bytes, int, int]:
    """The hero file for `image_bytes`: WebP, at most HERO_WIDTH wide, and never upscaled.

    Pure (bytes in, bytes and the stored size out), so the size rule is testable without a
    database or a disk. The mode handling is the endpoint's as it was: RGBA and palette images
    lose their alpha, every other mode is left to the WebP encoder.
    """
    img: Image.Image = Image.open(BytesIO(image_bytes))
    if img.mode in ("RGBA", "P"):
        img = img.convert("RGB")
    if img.width > HERO_WIDTH:
        ratio = HERO_WIDTH / img.width
        img = img.resize((HERO_WIDTH, int(img.height * ratio)), Image.Resampling.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="WEBP", quality=WEBP_QUALITY, method=4)
    return buf.getvalue(), img.width, img.height


@router.get("/hero-status")
async def get_hero_status(db: Session = Depends(get_db)):
    """Return hero image info for all sites that have one (retired sites have none).

    The path is the hero row's own file. It used to be the literal `hero.webp`, which since the
    2026-09-20 hero repair names the *demoted* 800 px file on the 2,719 sites whose flag moved to
    a gallery image - and a gallery image keeps its own filename.
    """
    result = db.execute(_HERO_STATUS_SQL)
    out = {}
    for row in result:
        sid_short = row[0].replace("-", "")[:8]
        out[row[0]] = {
            "path": f"/data/images/wiki/{sid_short}/{row[3]}",
            "original_url": row[1] or "",
            "attribution_url": row[2] or "",
        }
    return out


@router.post("/{site_id}/set-hero")
async def set_hero(
    site_id: str,
    body: SetHeroRequest,
    db: Session = Depends(get_db),
    _user: DiscordUser = Depends(require_founder),
):
    """Download an image and set it as hero for a site."""
    import traceback

    try:
        # Validate site exists
        site_row = db.execute(
            text("SELECT id FROM unified_sites WHERE id = :id"),
            {"id": site_id},
        ).fetchone()
        if not site_row:
            raise HTTPException(status_code=404, detail="Site not found")

        # A removal applies to both the gallery and the site's thumbnail. Check before
        # fetching or replacing hero.webp, which is also served directly by nginx.
        selectable = db.execute(
            text(
                "SELECT "
                + SELECTABLE_HERO
                + " FROM wiki_images WHERE site_id = :sid AND original_url = :orig"
            ),
            {"sid": site_id, "orig": body.image_url},
        ).scalar()
        if selectable is False:
            raise HTTPException(status_code=409, detail=_EXCLUDED_IMAGE)

        # Load the image: local path or remote URL
        print(f"[set-hero] Loading image: {body.image_url}", flush=True)
        if body.image_url.startswith("/data/"):
            local_path = Path("/app/public") / body.image_url.lstrip("/")
            print(
                f"[set-hero] Resolved local path: {local_path} (exists={local_path.exists()})",
                flush=True,
            )
            if not local_path.exists():
                raise HTTPException(status_code=400, detail=f"Local image not found: {local_path}")
            image_bytes = local_path.read_bytes()
        else:
            headers = {
                "User-Agent": "AncientNerds/1.0 (https://ancientnerds.com; hero-image-download)"
            }
            async with httpx.AsyncClient(
                timeout=30, follow_redirects=True, headers=headers
            ) as client:
                resp = await client.get(body.image_url)
            if resp.status_code != 200:
                raise HTTPException(
                    status_code=400, detail=f"Failed to download image: HTTP {resp.status_code}"
                )
            image_bytes = resp.content

        print(f"[set-hero] Loaded {len(image_bytes)} bytes", flush=True)

        # Process with PIL: resize + convert to WebP
        webp, final_width, final_height = render_hero_webp(image_bytes)
        print(f"[set-hero] Processed image: {final_width}x{final_height}", flush=True)

        # A removal can commit during the download. Recheck under the row lock
        # of the upsert before changing either the previous hero or its files.
        current_hero_id = db.execute(
            text(
                """
                INSERT INTO wiki_images (site_id, filename, original_url, commons_page_url,
                    is_hero, is_lead, sort_order, source_type, width, height)
                VALUES (:sid, 'hero.webp', :orig, :attr, true, false, 0, 'manual', :w, :h)
                ON CONFLICT (site_id, original_url) DO UPDATE SET
                    filename = EXCLUDED.filename,
                    is_hero = EXCLUDED.is_hero,
                    is_excluded = false,
                    source_type = EXCLUDED.source_type,
                    commons_page_url = EXCLUDED.commons_page_url,
                    width = EXCLUDED.width,
                    height = EXCLUDED.height
                WHERE """
                + SELECTABLE_HERO
                + " RETURNING id"
            ),
            {
                "sid": site_id,
                "orig": body.image_url,
                "attr": body.attribution_url,
                "w": final_width,
                "h": final_height,
            },
        ).scalar()
        if current_hero_id is None:
            raise HTTPException(status_code=409, detail=_EXCLUDED_IMAGE)
        db.execute(
            text(
                "UPDATE wiki_images SET is_hero = false "
                "WHERE site_id = :sid AND is_hero = true AND id != :current_hero_id"
            ),
            {"sid": site_id, "current_hero_id": current_hero_id},
        )

        # Clean up stale hero.webp rows from previous hero changes. These
        # would otherwise duplicate the hero image in the gallery with
        # wrong attribution (they all resolve to /<sid>/hero.webp on disk).
        # - Local-path originals: restore filename to the real basename so the
        #   row remains a valid gallery entry (the source file still exists).
        # - External originals: no standalone local file exists, so hide them.
        #   One a founder removed while it was the hero stays a removed image.
        db.execute(
            text(
                """
                UPDATE wiki_images
                SET filename = CASE
                        WHEN original_url LIKE '/data/%' THEN regexp_replace(original_url, '^.*/', '')
                        WHEN is_excluded THEN filename
                        ELSE """
                + _REPLACED_HERO
                + """
                    END,
                    is_excluded = CASE
                        WHEN original_url LIKE '/data/%' THEN is_excluded
                        ELSE true
                    END
                WHERE site_id = :sid
                  AND filename = 'hero.webp'
                  AND id != :current_hero_id
            """
            ),
            {"sid": site_id, "current_hero_id": current_hero_id},
        )

        # Update thumbnail_url on unified_sites
        import time

        site_id_short = site_id.replace("-", "")[:8]
        thumb_path = f"/data/images/wiki/{site_id_short}/hero.webp?v={int(time.time())}"
        db.execute(
            text("UPDATE unified_sites SET thumbnail_url = :thumb WHERE id = :sid"),
            {"thumb": thumb_path, "sid": site_id},
        )

        site_dir = IMAGE_DIR / site_id_short
        site_dir.mkdir(parents=True, exist_ok=True)
        hero_path = site_dir / "hero.webp"
        hero_path.write_bytes(webp)
        # The small copies of the old hero.webp (pipeline.wiki_thumbs: the 480 px gallery tile,
        # the 800 px phone hero the site page's srcset names since 2026-10-20) carry the same
        # name and would keep showing the replaced picture until the next sync; with them gone
        # nginx serves the new original. Plain paths, no import of pipeline.wiki_thumbs (the
        # layer contract of pyproject.toml); a test keeps DERIVED_TREES in line with it.
        for derived_tree in DERIVED_TREES:
            (IMAGE_DIR.parent / derived_tree / site_id_short / "hero.webp").unlink(missing_ok=True)

        db.commit()
        # Invalidate /sites/all cache so the new hero shows immediately
        cache_delete_pattern("sites:all:*")
        print(f"[set-hero] Success! thumbnail_url={thumb_path}", flush=True)
        return {"success": True, "path": thumb_path}

    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        tb = traceback.format_exc()
        print(f"[set-hero] FAILED: {e}\n{tb}", flush=True)
        raise HTTPException(status_code=500, detail="Internal error setting hero image") from None


class RemoveImageRequest(BaseModel):
    image_url: str


@router.post("/{site_id}/remove-image")
async def remove_image(
    site_id: str,
    body: RemoveImageRequest,
    db: Session = Depends(get_db),
    _user: DiscordUser = Depends(require_founder),
):
    """Exclude a wiki image from a site gallery (soft-delete, prevents re-fetching)."""
    try:
        # Find the image row
        row = db.execute(
            text(
                "SELECT id, filename FROM wiki_images WHERE site_id = :sid AND original_url = :url"
            ),
            {"sid": site_id, "url": body.image_url},
        ).fetchone()
        if not row:
            # Image not in our DB yet — insert as excluded so connectors won't show it
            db.execute(
                text("""
                    INSERT INTO wiki_images (site_id, filename, original_url, is_hero, is_lead, is_excluded, sort_order, source_type)
                    VALUES (:sid, 'excluded', :url, false, false, true, 0, 'manual')
                """),
                {"sid": site_id, "url": body.image_url},
            )
        else:
            # Mark as excluded
            db.execute(
                text(
                    "UPDATE wiki_images SET is_excluded = true, is_hero = false, "
                    "filename = CASE WHEN filename = "
                    + _REPLACED_HERO
                    + " THEN 'excluded' ELSE filename END WHERE id = :id"
                ),
                {"id": row[0]},
            )
        # A previous hero can share hero.webp with its replacement. Keep that
        # thumbnail while a visible row still refers to the same file.
        local = f"/data/images/wiki/{site_id.replace('-', '')[:8]}/{row[1]}" if row else None
        cleared = db.execute(
            text("""
                UPDATE unified_sites SET thumbnail_url = NULL
                WHERE id = :sid AND (
                    thumbnail_url = :url
                    OR (split_part(thumbnail_url, '?', 1) = :local
                        AND NOT EXISTS (
                            SELECT 1 FROM wiki_images
                            WHERE site_id = :sid AND filename = :filename
                              AND is_excluded IS NOT TRUE
                        ))
                )
            """),
            {
                "sid": site_id,
                "url": body.image_url,
                "local": local,
                "filename": row[1] if row else None,
            },
        )
        db.commit()
        if affected_rows(cleared):
            cache_delete_pattern("sites:all:*")
        return {"success": True}

    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"[remove-image] FAILED: {e}", flush=True)
        raise HTTPException(status_code=500, detail="Internal error removing image") from None


@router.get("/{site_id}")
async def get_wiki_images(site_id: str, db: Session = Depends(get_db)):
    """Get locally cached wiki images for a site (none for a retired site)."""
    result = db.execute(_SITE_IMAGES_SQL, {"site_id": site_id})

    images = []
    for row in result:
        site_id_short = str(row.site_id).replace("-", "")[:8]
        images.append(
            {
                "url": f"/data/images/wiki/{site_id_short}/{row.filename}",
                # The gallery's tile: the 480 px copy (pipeline/wiki_thumbs.py); nginx
                # answers with the image itself where no copy exists yet.
                "thumb": f"/data/images/wiki-thumbs/{site_id_short}/{row.filename}",
                "title": row.title,
                "author": row.author,
                "authorUrl": row.author_url,
                "license": row.license,
                "licenseUrl": row.license_url,
                "commonsUrl": row.commons_page_url,
                "originalUrl": row.original_url,
                "isHero": row.is_hero,
                "isLead": row.is_lead,
                "width": row.width,
                "height": row.height,
            }
        )

    # Also return excluded URLs so frontend can filter connector results
    excluded_rows = db.execute(
        text(
            "SELECT original_url FROM wiki_images WHERE site_id = :site_id AND is_excluded = true"
        ),
        {"site_id": site_id},
    )
    excluded = [r[0] for r in excluded_rows]

    return {"images": images, "excluded": excluded}
