"""Every supported coding tool must receive the same complete project instructions."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_agents_share_one_instruction_file():
    instructions = ROOT / "AGENTS.md"
    assert instructions.is_file()
    assert not (ROOT / "CLAUDE.md").exists(), "A second root file shadows the shared instructions"
    assert 0 < instructions.stat().st_size < 32 * 1024, "Some clients truncate at 32 KiB"
    assert "scripts/check.sh" in instructions.read_text(encoding="utf-8")


def test_hooks_name_setup_instructions_that_exist():
    # A blocked push prints this reference as its only way out.
    references = [
        reference
        for hook in sorted((ROOT / ".githooks").iterdir())
        for reference in re.findall(
            r"\(([\w./-]+\.md), section '([^']+)'\)", hook.read_text(encoding="utf-8")
        )
    ]
    assert references
    for document, section in references:
        path = ROOT / document
        assert path.is_file(), f"A hook sends the reader to {document}, which does not exist"
        headings = re.findall(r"^#+ (.+?)\s*$", path.read_text(encoding="utf-8"), re.MULTILINE)
        assert section in headings, f"{document} has no section {section!r}"
