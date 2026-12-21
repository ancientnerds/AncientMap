"""The Opus handoff directory (`scripts/remediation/opus_handoff.py`): export, answer, validate, read.

Owner order 2026-09-23: every model judgement of the remediation is answered by Opus agents of the
orchestrating session, through files. Nothing here calls a model, opens a socket or starts a process
other than the CLI's own interpreter; the answers are written by the tests.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
REMEDIATION = REPO / "scripts" / "remediation"
if str(REMEDIATION) not in sys.path:
    sys.path.insert(0, str(REMEDIATION))

import opus_handoff as OH  # noqa: E402

PROMPT = "<question>\nIs the stored value wrong?\n</question>\n\nÖtzi's cave, 3300 BC\n"
LABEL = "site-1/description"
NOW = "2026-09-23T12:00:00+00:00"


def _export(root: Path, prompt: str = PROMPT, **overrides: object) -> bool:
    kwargs: dict[str, object] = {
        "batch_id": "batch-0001",
        "stage": "finder",
        "label": LABEL,
        "field": "description",
        "prompt": prompt,
    }
    kwargs.update(overrides)
    return OH.export(root, **kwargs)  # type: ignore[arg-type]


def _answer(root: Path, text: str = "VERDICT: CORRECT\n", **overrides: object) -> bool:
    kwargs: dict[str, object] = {
        "batch_id": "batch-0001",
        "stage": "finder",
        "label": LABEL,
        "text": text,
        "answered_by": "opus-agent-1",
        "model": OH.OPUS_MODEL,
        "now": lambda: NOW,
    }
    kwargs.update(overrides)
    return OH.write_answer(root, **kwargs)  # type: ignore[arg-type]


def _answer_file(root: Path) -> Path:
    return root / OH.answer_relpath("batch-0001", "finder", LABEL)


def _rewrite(root: Path, **changes: object) -> None:
    path = _answer_file(root)
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(changes)
    path.write_text(json.dumps(data), encoding="utf-8")


def _read(root: Path, prompt: str = PROMPT) -> OH.Answer:
    return OH.read_answer(root, batch_id="batch-0001", stage="finder", label=LABEL, prompt=prompt)


# ------------------------------------------------------------------------------------ the model


def test_every_answer_names_the_one_pinned_opus_model() -> None:
    """`OPUS_MODEL` stays Opus 5.5's stamp: the answers recorded on it name it (D159)."""
    assert OH.OPUS_MODEL == "anthropic/claude-opus-5-5 (Claude Code agent)"
    assert "deepseek" not in OH.OPUS_MODEL.lower()


def test_the_answer_models_are_opus_sonnet_haiku_and_the_recorded_minimax() -> None:
    """Owner decision 2026-10-01: the orchestrator runs Opus 5.5, every answering subagent Sonnet
    5.5. Owner decision 2026-10-03: MiniMax Code (`mcode`, `MiniMax-M3.1-Flash-Preview`) replaces
    Claude Code, so an answer may name that model too. Owner decision D6 of 2026-10-08: Claude only
    again, with Haiku 5.5 for the cheap roles. Owner decision D153 of 2026-11-10: Fable 5.2 for
    every role; D157 of 2026-11-11: Opus 5.5; D159 of 2026-12-21: Opus 5.6 for every role from then
    on. The six stamps are pinned; an answer recorded before stays valid, so the Opus 5.5, Sonnet,
    Haiku and Fable entries stay beside Opus 5.6's and the MiniMax entry stays for reading."""
    assert OH.OPUS_5_6_MODEL == "anthropic/claude-opus-5-6 (Claude Code agent)"
    assert OH.SONNET_MODEL == "anthropic/claude-sonnet-5-5 (Claude Code agent)"
    assert OH.HAIKU_MODEL == "anthropic/claude-haiku-5-5 (Claude Code agent)"
    assert OH.FABLE_MODEL == "anthropic/claude-fable-5-2 (Claude Code agent)"
    assert OH.MINIMAX_MODEL == "minimax/MiniMax-M3.1-Flash-Preview (MiniMax Code agent)"
    assert dict(OH.ANSWER_MODELS) == {
        "claude-opus-5-6": OH.OPUS_5_6_MODEL,
        "claude-opus-5-5": OH.OPUS_MODEL,
        "claude-sonnet-5-5": OH.SONNET_MODEL,
        "claude-haiku-5-5": OH.HAIKU_MODEL,
        "claude-fable-5-2": OH.FABLE_MODEL,
        "MiniMax-M3.1-Flash-Preview": OH.MINIMAX_MODEL,
    }
    assert dict(OH.ANSWER_FAMILIES) == {
        "claude-opus-5-6": "opus",
        "claude-opus-5-5": "opus",
        "claude-sonnet-5-5": "sonnet",
        "claude-haiku-5-5": "haiku",
        "claude-fable-5-2": "fable",
        "MiniMax-M3.1-Flash-Preview": "minimax",
    }


def test_a_new_answer_may_name_only_the_claude_ids() -> None:
    """D6: new answers are Claude's. The MiniMax id stays in `ANSWER_MODELS` so the answers already
    recorded can be read and validated, but nothing new may name it. D159: Opus 5.6 first - it is
    the model of every role, and the registry holds a role's answer to it; the other ids stay for
    the applied moves (D153's Fable and D157's Opus 5.5 among them), a candidate trial and the
    stamps a reader counts as Claude's."""
    assert OH.NEW_ANSWER_MODELS == (
        "claude-opus-5-6",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-fable-5-2",
    )
    assert set(OH.NEW_ANSWER_MODELS) < set(OH.ANSWER_MODELS)
    assert set(OH.ANSWER_MODELS) - set(OH.NEW_ANSWER_MODELS) == {"MiniMax-M3.1-Flash-Preview"}


@pytest.mark.parametrize(
    "stamp",
    [
        OH.OPUS_5_6_MODEL,
        OH.OPUS_MODEL,
        OH.SONNET_MODEL,
        OH.HAIKU_MODEL,
        OH.FABLE_MODEL,
        OH.MINIMAX_MODEL,
    ],
)
def test_each_answer_model_stamp_is_written_read_and_validated(tmp_path: Path, stamp: str) -> None:
    _export(tmp_path)
    assert _answer(tmp_path, model=stamp) is True

    assert _read(tmp_path).model == stamp
    assert json.loads(_answer_file(tmp_path).read_text(encoding="utf-8"))["model"] == stamp
    result = OH.validate(tmp_path)
    assert result.ok and len(result.answered) == 1


@pytest.mark.parametrize(
    "stamp",
    [
        "opencode-go/deepseek-v4.1-flash",
        "anthropic/claude-haiku-5 (Claude Code agent)",
        "claude-sonnet-5-5",  # the model id, not the stamp: the CLI maps one to the other
        "anthropic/claude-sonnet-5-5",
        "claude-fable-5-2",  # the Fable model id, not its stamp
        "anthropic/claude-fable-5 (Claude Code agent)",
        "MiniMax-M3.1-Flash-Preview",  # the MiniMax model id, not its stamp, either
        "",
    ],
)
def test_a_model_outside_the_five_stamps_is_refused_on_write_read_and_validate(
    tmp_path: Path, stamp: str
) -> None:
    _export(tmp_path)
    with pytest.raises(OH.HandoffError, match="wrong model"):
        _answer(tmp_path, model=stamp)
    assert not _answer_file(tmp_path).exists()

    _answer(tmp_path)
    _rewrite(tmp_path, model=stamp)
    with pytest.raises(OH.HandoffError, match="wrong model"):
        _read(tmp_path)
    result = OH.validate(tmp_path)
    assert [e["why"][:11] for e in result.malformed] == ["wrong model"]


def test_write_answer_has_no_default_model(tmp_path: Path) -> None:
    _export(tmp_path)
    with pytest.raises(TypeError, match="model"):
        OH.write_answer(  # type: ignore[call-arg]
            tmp_path,
            batch_id="batch-0001",
            stage="finder",
            label=LABEL,
            text="VERDICT: CORRECT\n",
            answered_by="opus-agent-1",
        )


# ------------------------------------------------------------------------------------ the export


def test_an_export_writes_the_exact_prompt_and_one_manifest_line(tmp_path: Path) -> None:
    assert _export(tmp_path) is True

    prompt_file = tmp_path / "batch-0001" / "finder" / "site-1%2Fdescription.prompt.txt"
    assert prompt_file.read_bytes() == PROMPT.encode("utf-8")
    lines = (tmp_path / "batch-0001" / "MANIFEST.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [
        {
            "batch_id": "batch-0001",
            "stage": "finder",
            "label": LABEL,
            "field": "description",
            "prompt_sha256": OH.prompt_sha256(PROMPT),
            "prompt_path": "batch-0001/finder/site-1%2Fdescription.prompt.txt",
            "answer_path": "batch-0001/finder/site-1%2Fdescription.answer.json",
            "image_path": None,
        }
    ]
    assert OH.manifest(tmp_path) == [json.loads(lines[0])]


def test_the_same_prompt_exported_twice_is_one_question(tmp_path: Path) -> None:
    assert _export(tmp_path) is True
    assert _export(tmp_path) is False
    assert len(OH.manifest(tmp_path)) == 1


def test_a_different_prompt_for_an_exported_question_is_refused_even_without_its_file(
    tmp_path: Path,
) -> None:
    """The manifest, not the prompt file, is what says a question was asked: an answer may exist."""
    _export(tmp_path)
    (tmp_path / OH.prompt_relpath("batch-0001", "finder", LABEL)).unlink()

    with pytest.raises(OH.HandoffError, match="never replaced"):
        _export(tmp_path, prompt=PROMPT + "a second version\n")
    assert not (tmp_path / OH.prompt_relpath("batch-0001", "finder", LABEL)).exists()


def test_the_finder_and_the_reviewer_of_one_field_are_two_questions(tmp_path: Path) -> None:
    _export(tmp_path)
    assert _export(tmp_path, prompt="the reviewer's question\n", stage="reviewer") is True
    assert {(row["stage"], row["label"]) for row in OH.manifest(tmp_path)} == {
        ("finder", LABEL),
        ("reviewer", LABEL),
    }


def test_an_image_is_written_with_its_question_and_is_never_replaced(tmp_path: Path) -> None:
    jpeg = b"\xff\xd8\xff\xe0 the exact bytes"
    assert _export(tmp_path, image_name="4711", image=jpeg) is True

    assert (tmp_path / "images" / "4711.jpg").read_bytes() == jpeg
    assert OH.manifest(tmp_path)[0]["image_path"] == "images/4711.jpg"
    with pytest.raises(OH.HandoffError, match="an image needs its name and its bytes"):
        _export(tmp_path, stage="other", image_name="4712")
    with pytest.raises(OH.HandoffError, match="never replaced"):
        _export(tmp_path)  # the same question without its image is another question


@pytest.mark.parametrize(
    ("batch_id", "stage"),
    [("../outside", "finder"), ("a/b", "finder"), ("images", "finder"), ("batch-1", "..")],
)
def test_a_batch_id_or_stage_that_is_not_one_plain_name_is_refused(
    tmp_path: Path, batch_id: str, stage: str
) -> None:
    with pytest.raises(OH.HandoffError):
        _export(tmp_path, batch_id=batch_id, stage=stage)
    assert list(tmp_path.iterdir()) == []


# ------------------------------------------------------------------------------------ the answers


def test_an_answer_is_read_for_exactly_its_prompt(tmp_path: Path) -> None:
    _export(tmp_path)
    assert _answer(tmp_path) is True

    answer = _read(tmp_path)
    assert answer == OH.Answer(
        text="VERDICT: CORRECT\n",
        answered_by="opus-agent-1",
        answered_at=NOW,
        model=OH.OPUS_MODEL,
    )
    stored = json.loads(_answer_file(tmp_path).read_text(encoding="utf-8"))
    assert set(stored) == OH.ANSWER_KEYS
    assert stored["prompt_sha256"] == OH.prompt_sha256(PROMPT)
    assert stored["model"] == OH.OPUS_MODEL


def test_a_missing_answer_is_refused(tmp_path: Path) -> None:
    _export(tmp_path)
    with pytest.raises(OH.HandoffError, match="no answer at"):
        _read(tmp_path)


def test_an_answer_to_another_prompt_is_stale_and_refused(tmp_path: Path) -> None:
    _export(tmp_path)
    _answer(tmp_path)
    with pytest.raises(OH.HandoffError, match="stale"):
        _read(tmp_path, prompt=PROMPT + "the prompt the stage asks today\n")


def test_an_answer_by_another_model_is_refused(tmp_path: Path) -> None:
    _export(tmp_path)
    _answer(tmp_path)
    _rewrite(tmp_path, model="opencode-go/deepseek-v4.1-flash")
    with pytest.raises(OH.HandoffError, match="wrong model"):
        _read(tmp_path)


def test_an_empty_answer_is_refused(tmp_path: Path) -> None:
    _export(tmp_path)
    _answer(tmp_path)
    _rewrite(tmp_path, text="  \n")
    with pytest.raises(OH.HandoffError, match="the text is empty"):
        _read(tmp_path)


def test_an_answer_that_is_not_exactly_the_answer_shape_is_refused(tmp_path: Path) -> None:
    _export(tmp_path)
    _answer(tmp_path)
    _rewrite(tmp_path, cost_usd=0.0)
    with pytest.raises(OH.HandoffError, match="malformed"):
        _read(tmp_path)
    _rewrite(tmp_path, cost_usd=None)
    data = json.loads(_answer_file(tmp_path).read_text(encoding="utf-8"))
    del data["cost_usd"]
    data["answered_at"] = "2026-09-23T12:00:00"  # no zone: not a time anybody can order
    _answer_file(tmp_path).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(OH.HandoffError, match="no time zone"):
        _read(tmp_path)
    _answer_file(tmp_path).write_text("{not json", encoding="utf-8")
    with pytest.raises(OH.HandoffError, match="not JSON"):
        _read(tmp_path)


def test_the_answer_helper_names_the_exported_prompts_own_digest(tmp_path: Path) -> None:
    """An agent never computes a digest: the helper reads it off the manifest and the prompt file."""
    with pytest.raises(OH.HandoffError, match="never exported"):
        _answer(tmp_path)
    _export(tmp_path)
    (tmp_path / OH.prompt_relpath("batch-0001", "finder", LABEL)).write_text(
        "a prompt edited after the export", encoding="utf-8"
    )
    with pytest.raises(OH.HandoffError, match="not the prompt the manifest names"):
        _answer(tmp_path)
    assert not _answer_file(tmp_path).exists()


def test_an_answer_is_written_once(tmp_path: Path) -> None:
    _export(tmp_path)
    assert _answer(tmp_path) is True
    assert _answer(tmp_path, now=lambda: "2026-09-24T08:00:00+00:00") is False  # the same text
    with pytest.raises(OH.HandoffError, match="already holds another answer"):
        _answer(tmp_path, text="VERDICT: WRONG\n")
    assert _read(tmp_path).text == "VERDICT: CORRECT\n"
    _export(tmp_path, label="site-2/description", prompt=PROMPT + "2\n")
    with pytest.raises(OH.HandoffError, match="the text is empty"):
        _answer(tmp_path, label="site-2/description", text=" ")


# ------------------------------------------------------------------------------------ the validator


def test_the_validator_reports_what_is_missing_stale_malformed_or_orphaned(tmp_path: Path) -> None:
    for number in range(1, 6):
        _export(tmp_path, label=f"site-{number}/description", prompt=f"{PROMPT}{number}\n")
    for number in (1, 2, 3):
        _answer(tmp_path, label=f"site-{number}/description")
    stale = tmp_path / OH.answer_relpath("batch-0001", "finder", "site-2/description")
    data = json.loads(stale.read_text(encoding="utf-8"))
    data["prompt_sha256"] = "0" * 64
    stale.write_text(json.dumps(data), encoding="utf-8")
    wrong = tmp_path / OH.answer_relpath("batch-0001", "finder", "site-3/description")
    data = json.loads(wrong.read_text(encoding="utf-8"))
    data["model"] = "deepseek-v4-flash-vision-exp"
    wrong.write_text(json.dumps(data), encoding="utf-8")
    edited = tmp_path / OH.prompt_relpath("batch-0001", "finder", "site-4/description")
    edited.write_text("changed after the export", encoding="utf-8")
    orphan = tmp_path / "batch-0001" / "finder" / "nobody%2Fasked.answer.json"
    orphan.write_text("{}", encoding="utf-8")

    result = OH.validate(tmp_path)

    assert not result.ok
    assert [e["label"] for e in result.answered] == ["site-1/description"]
    assert [e["label"] for e in result.stale] == ["site-2/description"]
    assert [(e["label"], e["why"][:11]) for e in result.malformed] == [
        ("site-3/description", "wrong model"),
        ("site-4/description", "the exporte"),
    ]
    assert [e["label"] for e in result.missing] == ["site-5/description"]
    assert result.orphans == ["batch-0001/finder/nobody%2Fasked.answer.json"]


def test_a_fully_answered_directory_validates(tmp_path: Path) -> None:
    _export(tmp_path)
    _export(tmp_path, stage="reviewer", prompt="the reviewer's question\n")
    _answer(tmp_path)
    _answer(tmp_path, stage="reviewer", text="REFUTED: NO\n")

    result = OH.validate(tmp_path)

    assert result.ok and len(result.answered) == 2
    assert result.to_dict()["questions"] == 2


def test_the_cli_validates_and_answers(tmp_path: Path) -> None:
    _export(tmp_path)
    script = str(REMEDIATION / "opus_handoff.py")
    env_run = {"capture_output": True, "text": True, "encoding": "utf-8", "check": False}

    first = subprocess.run([sys.executable, script, "validate", "--dir", str(tmp_path)], **env_run)
    assert first.returncode == 1 and len(json.loads(first.stdout)["missing"]) == 1

    text = tmp_path / "answer.txt"
    text.write_bytes("VERDICT: CORRECT - Ötzi\n".encode())
    argv = [
        sys.executable,
        script,
        "answer",
        "--dir",
        str(tmp_path),
        "--batch-id",
        "batch-0001",
        "--stage",
        "finder",
        "--label",
        LABEL,
        "--answered-by",
        "opus-agent-7",
        "--text-file",
        str(text),
    ]
    without = subprocess.run(argv, **env_run)  # no --model: refused, nothing is written
    assert without.returncode == 2 and "--model" in without.stderr
    assert not _answer_file(tmp_path).exists()
    third = subprocess.run([*argv, "--model", "claude-haiku-5"], **env_run)
    assert third.returncode == 2 and "invalid choice" in third.stderr
    assert not _answer_file(tmp_path).exists()

    wrote = subprocess.run([*argv, "--model", "claude-sonnet-5-5"], **env_run)
    assert wrote.returncode == 0, wrote.stderr
    assert _read(tmp_path).text == "VERDICT: CORRECT - Ötzi\n"
    assert _read(tmp_path).model == OH.SONNET_MODEL

    second = subprocess.run([sys.executable, script, "validate", "--dir", str(tmp_path)], **env_run)
    assert second.returncode == 0 and json.loads(second.stdout)["ok"] is True


def test_the_cli_offers_the_claude_models_and_refuses_minimax(tmp_path: Path) -> None:
    """D6 (2026-10-08): `--model` offers exactly `NEW_ANSWER_MODELS`. A MiniMax Code run can no longer
    record a new answer, however the recorded ones stay readable (the stamp tests above). D153
    (2026-11-10): the answering agents run as Fable 5.2, and the recorder stamps them so. D159
    (2026-12-21): they run as Opus 5.6, and the recorder stamps them so, not as Opus 5.5."""
    _export(tmp_path)
    text = tmp_path / "answer.txt"
    text.write_text("VERDICT: CORRECT - Ötzi\n", encoding="utf-8")
    argv = [
        sys.executable,
        str(REMEDIATION / "opus_handoff.py"),
        "answer",
        "--dir",
        str(tmp_path),
        "--batch-id",
        "batch-0001",
        "--stage",
        "finder",
        "--label",
        LABEL,
        "--answered-by",
        "agent-1",
        "--text-file",
        str(text),
    ]
    run = subprocess.run(
        [*argv, "--model", "MiniMax-M3.1-Flash-Preview"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert run.returncode == 2 and "invalid choice" in run.stderr
    assert not _answer_file(tmp_path).exists()

    haiku = subprocess.run(
        [*argv, "--model", "claude-haiku-5-5"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert haiku.returncode == 0, haiku.stderr
    assert _read(tmp_path).model == OH.HAIKU_MODEL

    _answer_file(tmp_path).unlink()  # an answer is written once: ask the recorder again
    fable = subprocess.run(
        [*argv, "--model", "claude-fable-5-2"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert fable.returncode == 0, fable.stderr
    assert (
        _read(tmp_path).model == OH.FABLE_MODEL == "anthropic/claude-fable-5-2 (Claude Code agent)"
    )

    _answer_file(tmp_path).unlink()
    opus = subprocess.run(
        [*argv, "--model", "claude-opus-5-6"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert opus.returncode == 0, opus.stderr
    assert (
        _read(tmp_path).model
        == OH.OPUS_5_6_MODEL
        == "anthropic/claude-opus-5-6 (Claude Code agent)"
    )
