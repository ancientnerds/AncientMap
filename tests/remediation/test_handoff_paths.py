"""A round must point to the files it exported, even from a different checkout."""

from pathlib import Path

import pytest
from acceptance import judge
from fields import handoff, owner_list, population
from identity import label_rounds
from l5 import handoff as l5
from wc import cli


def test_identity_import_finds_the_export_from_another_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    main = tmp_path / "main"
    worktree = tmp_path / "worktree"
    main.mkdir()
    worktree.mkdir()
    monkeypatch.setattr(label_rounds.common, "main_checkout", lambda: main)
    monkeypatch.chdir(worktree)
    run = tmp_path / "run"
    label_rounds.export_round(
        run, "dup", ["pair"], lambda *_: "A question", Path("handoff"), basis="snapshot"
    )
    monkeypatch.chdir(main)
    record = label_rounds.find_round(run, "dup", "r1")
    target = label_rounds.resolve(record.handoff)
    assert target == worktree / "handoff"
    assert (target / "r1-b01" / "MANIFEST.jsonl").is_file()


@pytest.mark.parametrize(("lane", "root"), [(handoff, "REPO"), (judge, "ROOT")])
def test_repo_relative_argument_outside_the_checkout_keeps_its_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane, root: str
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(lane, root, repo)
    monkeypatch.chdir(tmp_path)
    relative = Path("..") / "shared"
    assert lane._shown(relative) == (tmp_path / "shared").as_posix()
    assert lane._resolve(Path(lane._shown(relative))) == lane._resolve(relative).resolve()


@pytest.mark.parametrize("lane", [l5, handoff, judge, owner_list, population, cli])
def test_equivalent_paths_name_the_same_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lane
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    monkeypatch.setattr(lane, "ROOT" if lane is judge else "REPO", repo)
    external = tmp_path / "shared"
    assert lane._shown(external / ".." / "shared") == external.as_posix()
    assert lane._shown(repo / "output" / "run") == "output/run"
