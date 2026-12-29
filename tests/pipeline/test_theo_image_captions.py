"""Tests for deterministic caption builder + markdown section inserter."""

from __future__ import annotations

from pipeline.lyra.image_fetcher import ImageCandidate
from pipeline.lyra.theo_image_captions import (
    build_caption,
    find_section_for_claim,
    image_markdown,
    insert_image_after_section,
)


def _cand(**kw):
    base = {
        "url": "https://u/a.jpg",
        "source": "wikimedia",
        "title": "Nebra Sky Disc",
        "description": "",
        "artist": "Frank Vincentz",
        "license": "Public Domain",
        "license_url": "https://creativecommons.org/publicdomain/",
        "thumbnail_url": "",
        "metadata": {},
    }
    base.update(kw)
    return ImageCandidate(**base)


def test_image_links_survive_gallery_parsing_and_source_repair():
    from pipeline.lyra.fix_source_urls import _encode_source_links
    from scripts.apply_meaningful_gallery import IMAGE_BLOCK_RE, render_block

    image = "/data/research-images/sky_(disc).jpg"
    source = "https://example.org/Münze_(1904)?ref=%28A%29#(B)"
    link = "[Source](https://example.org/Münze_%281904%29?ref=%28A%29#%28B%29)"
    pick = {"image_url": image, "source_url": source, "caption": "Disc"}
    for block in (image_markdown(_cand(url=source), image, ""), render_block(pick)):
        match = IMAGE_BLOCK_RE.fullmatch(block.strip())
        assert match and match["src"] == "/data/research-images/sky_%28disc%29.jpg"
        assert block.strip().endswith(link)
        assert _encode_source_links(block) == (block, 0)
    assert _encode_source_links(f"[Source]({source})") == (link, 1)


def test_caption_includes_title_source_and_rationale():
    """Caption renders title, attribution, source, and a DESCRIPTIVE rationale.

    License is intentionally NOT rendered (see build_caption docstring) —
    readers don't care about CC BY-SA 4.0 and the [Source] link below the
    caption takes them to the page where the license is shown in context.
    """
    c = _cand()
    cap = build_caption(c, rationale="A Bronze Age disc from Saxony-Anhalt, ca. 1600 BCE.")
    assert "Nebra Sky Disc" in cap
    assert "Frank Vincentz" in cap
    assert "Wikimedia" in cap
    assert "Bronze Age disc" in cap
    # License is deliberately omitted from the caption body.
    assert "Public Domain" not in cap
    assert "CC BY" not in cap


def test_caption_drops_meta_voice_rationale():
    """Editorial meta-voice never reaches the public caption (2026-07-31):
    rationales talking about the paper/reader/evidence apparatus are dropped
    entirely — the caption then shows only title + attribution."""
    c = _cand()
    for rationale in [
        "The disc is the direct evidence for the claim.",
        "Lets the reader verify that the Eridu Genesis predates the Akkadian versions.",
        "Image placed by the paper writer as visual evidence for this passage.",
    ]:
        cap = build_caption(c, rationale=rationale)
        assert "Nebra Sky Disc" in cap and "Wikimedia" in cap
        for leak in ("reader", "writer", "evidence", "claim", "passage"):
            assert leak not in cap.lower()


def test_caption_never_fabricates_missing_metadata():
    c = _cand(artist="")
    cap = build_caption(c, rationale="x")
    # Missing artist omitted, not guessed
    assert "Unknown" not in cap
    assert "by {" not in cap


def test_insert_image_after_section_places_before_next_heading():
    paper = (
        "# Title\n\n"
        "## Intro\n\nIntro text.\n\n"
        "## Findings\n\nThe Nebra Sky Disc dates to 1600 BCE [1].\n\n"
        "## Conclusion\n\nWrap up."
    )
    out = insert_image_after_section(
        paper,
        section_heading="Findings",
        image_markdown="![Nebra Sky Disc](/x.jpg)\n\n*caption*",
    )
    assert "![Nebra Sky Disc]" in out
    # Image must land inside Findings, before Conclusion
    findings_start = out.index("## Findings")
    conclusion_start = out.index("## Conclusion")
    img_pos = out.index("![Nebra Sky Disc]")
    assert findings_start < img_pos < conclusion_start


def test_insert_image_no_op_when_section_missing():
    paper = "# Title\n\n## Intro\n\nOnly section."
    out = insert_image_after_section(paper, "Findings", "![x](/x.jpg)")
    assert out == paper


def test_find_section_for_claim_matches_by_distinctive_phrase():
    paper = (
        "# Title\n\n"
        "## Sky Beings\n\nThe Pyramid Texts at Saqqara describe divine beings [1].\n\n"
        "## Stonework\n\nPuma Punku's H-blocks show precision [2]."
    )
    claim = "The Pyramid Texts at Saqqara describe divine beings"
    assert find_section_for_claim(paper, claim) == "Sky Beings"


def test_find_section_for_claim_returns_none_when_not_found():
    paper = "# T\n\n## Only\n\nPlaceholder."
    assert find_section_for_claim(paper, "unrelated claim text") is None


# ---------------------------------------------------------------------------
# find_section_for_citation + find_section_for_claim_with_registry
# ---------------------------------------------------------------------------

from unittest.mock import MagicMock  # noqa: E402

from pipeline.lyra.theo_image_captions import (  # noqa: E402
    find_section_for_citation,
    find_section_for_claim_with_registry,
)


def test_find_section_for_citation_hits_first_occurrence():
    paper = (
        "# Title\n\n"
        "## Sky Beings\n\nThe Pyramid Texts describe divine beings [3].\n\n"
        "## Stonework\n\nPuma Punku precision [7].\n\n"
        "## References\n\n[3] Source three — https://a\n[7] Source seven — https://b"
    )
    assert find_section_for_citation(paper, 3) == "Sky Beings"
    assert find_section_for_citation(paper, 7) == "Stonework"


def test_find_section_for_citation_ignores_references_section():
    paper = (
        "# Title\n\n## Intro\n\nPlain prose no citations.\n\n"
        "## References\n\n[3] Only in refs — https://x"
    )
    assert find_section_for_citation(paper, 3) is None


def test_find_section_for_citation_rejects_invalid_number():
    assert find_section_for_citation("anything", 0) is None
    assert find_section_for_citation("anything", -1) is None


def test_find_section_for_claim_with_registry_uses_first_matching_source():
    registry = MagicMock()
    registry.reference_numbers = {"sid_a": 3, "sid_b": 99}
    paper = "# Title\n\n## Sky Beings\n\nClaim [3].\n\n## Stonework\n\nDifferent claim [8]."
    assert find_section_for_claim_with_registry(paper, ["sid_a", "sid_b"], registry) == "Sky Beings"


def test_find_section_for_claim_with_registry_returns_none_when_no_citation_in_prose():
    registry = MagicMock()
    registry.reference_numbers = {"sid_a": 3}
    paper = "# T\n\n## Intro\n\nNo citations at all."
    assert find_section_for_claim_with_registry(paper, ["sid_a"], registry) is None


def test_find_section_for_claim_with_registry_handles_missing_source_ids():
    registry = MagicMock()
    registry.reference_numbers = {}
    paper = "# T\n\n## Intro\n\n[1]"
    assert find_section_for_claim_with_registry(paper, [], registry) is None
    assert find_section_for_claim_with_registry(paper, ["unknown_sid"], registry) is None


def test_caption_drops_multilingual_source_description():
    """A Wikimedia description carrying a non-Latin translation is NOT usable
    caption prose — it is the pipeline's own text, and the artifact gate's
    language-bleed check would hold the finished paper over it (2026-08-31:
    Yonaguni + Sumerian-ziggurat papers held for exactly this). Fall back to
    the rationale, which is always Latin-script.
    """
    c = _cand(
        title="SumerianZiggurat",
        description="English: Sumerian ziggurat; Arabic: الزقورة السومرية",
    )
    cap = build_caption(c, rationale="A mudbrick ziggurat platform in southern Mesopotamia.")
    assert "الزقورة" not in cap
    assert "mudbrick ziggurat platform" in cap


def test_caption_keeps_latin_source_description():
    """The non-Latin rule must not cost us ordinary source descriptions."""
    c = _cand(description="Bronze Age sky disc found near Nebra")
    cap = build_caption(c, rationale="Unused rationale.")
    assert "Bronze Age sky disc found near Nebra" in cap


def test_caption_drops_non_latin_artist_and_keeps_the_source_credit():
    """A Commons uploader name in another script is not English prose.

    It landed in the paper's `Photo:` line on 2026-10-06 (the Quantum-Zeno
    paper, neuron diagram "Neuron ar.JPG", artist "ترجمان05") and failed the
    artifact gate's language-bleed check. The credit survives through the
    source label and the [Source] link, which point at the file page naming
    the uploader.
    """
    c = _cand(title="Neuron ar", artist="ترجمان05")
    cap = build_caption(c, rationale="A diagram of a nerve cell and its parts.")
    assert "ترجمان" not in cap
    assert "Photo: Wikimedia Commons" in cap
    assert "A diagram of a nerve cell and its parts." in cap


def test_caption_drops_a_non_latin_title_but_keeps_the_rationale():
    """The title lead is prose too; the same rule, the same neutral fallback."""
    c = _cand(title="神经网络", artist="Necati AKSU")
    cap = build_caption(c, rationale="A diagram of a nerve cell and its parts.")
    assert "神经网络" not in cap
    assert cap.startswith("*Untitled image.")
    assert "Photo: Necati AKSU" in cap


def test_caption_keeps_latin_title_and_artist():
    """The non-Latin rule must not cost us ordinary titles and artists."""
    c = _cand(title="Complete neuron cell diagram", artist="Necati AKSU")
    cap = build_caption(c, rationale="A diagram of a nerve cell and its parts.")
    assert "Complete neuron cell diagram" in cap
    assert "Photo: Necati AKSU" in cap


def test_caption_marks_an_unverified_image_as_illustration():
    """`weak`-verdict images embed, but must never read as evidence.

    The judge's middle verdict means "related, not literal". Showing such a
    picture with the same caption as a verified one would let it pass for
    proof of the claim it sits under.
    """
    c = _cand(title="Solar flare", artist="NASA")
    cap = build_caption(c, rationale="A solar flare erupting from the Sun.", verified=False)
    assert cap.startswith("*Illustration: ")
    assert "Solar flare" in cap
    assert "NASA" in cap


def test_verified_caption_carries_no_illustration_marker():
    c = _cand(title="Solar flare", artist="NASA")
    cap = build_caption(c, rationale="A solar flare erupting from the Sun.")
    assert "Illustration:" not in cap


def test_illustration_marker_keeps_the_attribution_split_parsable():
    """clean_image_titles and the HTML renderer split on `. Photo:` — the
    marker must not break that contract."""
    from pipeline.research_html_renderer import _ATTRIBUTION_SPLIT_RE

    c = _cand(title="Solar flare", artist="NASA", description="A flare in 2012")
    cap = build_caption(c, rationale="unused", verified=False).strip("*")
    m = _ATTRIBUTION_SPLIT_RE.match(cap)
    assert m is not None
    assert "Photo: NASA" in m.group("head")
