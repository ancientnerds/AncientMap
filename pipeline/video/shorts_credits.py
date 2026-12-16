# SPDX-License-Identifier: AGPL-3.0-only
"""Shorts require complete still credits (D28), including for older local exports."""

from collections.abc import Mapping
from urllib.parse import urlsplit

# The renderer runs without the remediation tools. A parity test checks D18 / X4
# against scripts/remediation/licenses.py, including the author-only exception.
FREE_LICENSES = frozenset({"cc0", "pd", "no restrictions", "copyrighted free use"})
FREE_LICENSE_PREFIXES = ("public domain", "pd-", "cc0 ")
AUTHOR_ONLY_LICENSES = frozenset({"attribution"})


def has_full_credit(image: Mapping) -> bool:
    """Keep authorless public-domain files, never infer a licence from a missing name."""
    name = (image.get("license") or "").strip().casefold()
    if not name or name in {"unknown", "license unknown"}:
        return False
    if name in FREE_LICENSES or name.startswith(FREE_LICENSE_PREFIXES):
        return True
    if (image.get("author") or "").strip().casefold() in {"", "unknown"}:
        return False
    if name in AUTHOR_ONLY_LICENSES:
        return True
    try:
        url = urlsplit((image.get("license_url") or "").strip())
    except ValueError:
        return False
    return url.scheme in {"http", "https"} and bool(url.hostname)


def credit_line(image: dict) -> str:
    """The credit the upload description must contain for this still."""
    byline = f" — {image['author']}" if image.get("author") else ""
    link = image.get("license_url") or ""
    line = (
        f"- {image.get('title') or image['filename']}{byline} ({image['license']}) "
        f"{image.get('commons_page_url') or image['original_url']} {link}"
    )
    return " ".join(line.split())


def current_credit(image: dict, exported: list[dict]) -> bool:
    """A fresh site.json can revoke an older images.json or selection.json entry."""
    if not has_full_credit(image) or not image.get("original_url") or image.get("id") is None:
        return False
    fields = ("id", "original_url", "commons_page_url", "author", "license", "license_url")
    return any(all(img.get(k) == image.get(k) for k in fields) for img in exported)


def require_credits(stills: list[dict], exported: list[dict] | None = None) -> None:
    """Reject an incomplete cached selection before rendering or writing upload copy."""
    for image in stills:
        if not (has_full_credit(image) if exported is None else current_credit(image, exported)):
            raise ValueError(f"Incomplete image credit for {image.get('filename', 'still')}")


def uncredited_stills(
    stills: list[dict], timeline: list[dict], exported: list[dict], description: str
) -> int:
    """Count stills with missing or ambiguous credits in an existing render."""
    credited: dict[str, bool] = {}
    lines = set(description.splitlines())
    for image in stills:
        path = image.get("local_path")
        if path:
            credited[path] = (
                path not in credited
                and current_credit(image, exported)
                and credit_line(image) in lines
            )
    return sum(
        not credited.get(segment.get("source", ""), False)
        for segment in timeline
        if segment["kind"] == "still"
    )
