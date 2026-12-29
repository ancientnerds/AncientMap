"""A positive reservation survives a failure of the other lookup."""

import pytest

from pipeline.lyra.training_corpus import DomainPolicy, parse_robots, reservation_for


@pytest.mark.parametrize(
    ("policy", "signal"),
    [
        (DomainPolicy(check_error="timeout", reserved_paths=("/work/",)), "tdmrep"),
        (
            DomainPolicy(
                check_error="timeout",
                robots=parse_robots("User-agent: *\nDisallow: /work/\n"),
            ),
            "robots_txt",
        ),
    ],
)
def test_positive_path_reservation_takes_precedence_over_lookup_failure(policy, signal):
    match = reservation_for("https://example.org/work/one", policy)
    assert match.opt_out is True
    assert match.signal == signal
    unknown = reservation_for("https://example.org/other", policy)
    assert unknown.opt_out is False
    assert unknown.signal == "check_failed"
