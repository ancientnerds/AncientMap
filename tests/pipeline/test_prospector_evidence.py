"""Each Prospector sighting must point at the named place in its own source."""

from types import SimpleNamespace

import pytest

from pipeline.lyra.prospector.corpus import StoryUnit
from pipeline.lyra.prospector.extract_radar import mentions_for
from pipeline.lyra.prospector.mentions import GroundingStats, ground_mentions


def _ground(text, name):
    stats = GroundingStats()
    raw = [{"name_as_written": name, "place_class": "site"}]
    return ground_mentions(raw, text, 0, text, stats), stats


def test_a_short_name_does_not_create_evidence_in_another_story():
    text = "Ur lies in Iraq.\n\nUruk is another site."
    found, stats = _ground(text, "Ur")
    assert [m.quote for m in found] == ["Ur lies in Iraq."]
    assert stats.grounded == 1


def test_a_name_found_only_inside_another_word_is_rejected():
    found, stats = _ground("The trip went to Uruk.", "Ur")
    assert not found
    assert (stats.grounded, stats.rejected) == (0, 1)


def test_case_insensitive_sighting_uses_offsets_in_the_original_unicode_string():
    text = "İzmir and EPHESUS."
    found, stats = _ground(text, "Ephesus")
    assert [m.char_start for m in found] == [text.index("EPHESUS")]
    assert found[0].name == "EPHESUS"
    assert (stats.grounded, stats.rejected) == (1, 0)


def test_quote_offset_tracks_trimmed_text_and_markdown_heading():
    text = "Bodies of water\n\n  ## Ur in Iraq\n\n   Ur and its hinterland."
    found, _ = _ground(text, "Ur")
    assert [m.quote for m in found] == ["Ur in Iraq", "Ur and its hinterland."]
    for m in found:
        assert text[m.quote_start : m.quote_start + len(m.quote)] == m.quote


@pytest.mark.parametrize(
    ("headline", "span"),
    [("İzmir to UR", (9, 11)), ("Uruk", (0, 0)), ("Uruk and Ur", (9, 11))],
)
def test_radar_locates_a_whole_name_in_the_original_headline(headline, span):
    radar = SimpleNamespace(name="Ur", items=[StoryUnit(1, "v", None, headline)])
    ((mention, _),) = mentions_for(radar)
    assert (mention.char_start, mention.char_end) == span
    assert mention.quote == headline
