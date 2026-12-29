"""Every supported coding tool must receive the same complete project instructions."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agents_share_one_instruction_file():
    instructions = ROOT / "AGENTS.md"
    assert instructions.is_file()
    assert not (ROOT / "CLAUDE.md").exists(), "A second root file shadows the shared instructions"
    assert 0 < instructions.stat().st_size < 32 * 1024, "Some clients truncate at 32 KiB"
    assert "scripts/check.sh" in instructions.read_text(encoding="utf-8")
