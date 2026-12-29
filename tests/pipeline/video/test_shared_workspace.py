"""Two sites whose names give the same directory must never build into it unnoticed.

Curated sites share names, and different names can give the same slug. The directory of a
short is named after the slug, so the second site would replace the first site's files.
"""

import json
from argparse import Namespace
from contextlib import nullcontext
from unittest.mock import Mock

import pytest

from pipeline.video import __main__ as cli
from pipeline.video import orchestrator, shorts_export

FIRST = "11111111-0000-4000-8000-000000000000"
SECOND = "22222222-0000-4000-8000-000000000000"


@pytest.fixture(autouse=True)
def assets(tmp_path, monkeypatch):
    monkeypatch.setattr(shorts_export, "ASSETS_ROOT", tmp_path)
    return tmp_path


def _site(site_id: str, name: str, **fields) -> dict:
    return {"id": site_id, "name": name, "slug": cli.slugify(name), "images": [], **fields}


def _export(monkeypatch, site: dict) -> None:
    monkeypatch.setattr(cli, "get_session", lambda: nullcontext(Mock()))
    monkeypatch.setattr(shorts_export, "export_site", lambda session, site_id: site)
    cli.run_short(Namespace(site_id=site["id"], name=None, steps="export"))


def _stored(assets, slug: str) -> dict:
    return json.loads((assets / slug / "site.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", ["Temple of Hera", "Temple of (Hera)"])
def test_an_export_never_replaces_another_sites_directory(assets, monkeypatch, name):
    _export(monkeypatch, _site(FIRST, "Temple of Hera"))
    with pytest.raises(RuntimeError, match=f"temple-of-hera.*{FIRST}.*{SECOND}"):
        _export(monkeypatch, _site(SECOND, name))
    assert _stored(assets, "temple-of-hera")["id"] == FIRST


def test_the_same_site_is_exported_again(assets, monkeypatch):
    _export(monkeypatch, _site(FIRST, "Temple of Hera", country="Italy"))
    _export(monkeypatch, _site(FIRST, "Temple of Hera", country="Greece"))
    assert _stored(assets, "temple-of-hera")["country"] == "Greece"


def test_an_offline_step_refuses_the_export_of_another_name(assets, monkeypatch):
    _export(monkeypatch, _site(FIRST, "Temple of Hera"))
    by_name = Namespace(site_id=None, name="Temple of Hera")
    assert cli._exported_site_dir(by_name) == assets / "temple-of-hera"
    with pytest.raises(SystemExit, match="holds 'Temple of Hera'"):
        cli._exported_site_dir(Namespace(site_id=None, name="Temple of (Hera)"))


def test_an_offline_step_never_picks_one_of_two_exports_of_a_renamed_site(assets, monkeypatch):
    by_id = Namespace(site_id=FIRST, name=None)
    _export(monkeypatch, _site(FIRST, "Heraion"))
    assert cli._exported_site_dir(by_id) == assets / "heraion"
    _export(monkeypatch, _site(FIRST, "Temple of Hera"))
    with pytest.raises(SystemExit, match="heraion, temple-of-hera"):
        cli._exported_site_dir(by_id)


def _candidates(monkeypatch, *rows: tuple[str, str]) -> list[dict]:
    session = Mock()
    session.execute.return_value.mappings.return_value.all.return_value = [
        {"id": site_id, "name": name} for site_id, name in rows
    ]
    monkeypatch.setattr(cli, "get_session", lambda: nullcontext(session))
    return cli.batch_candidates(4, 10)


def test_the_plan_names_the_twin_it_cannot_build(monkeypatch, caplog):
    plan = _candidates(monkeypatch, (FIRST, "Temple of Hera"), (SECOND, "Temple of Hera"))
    assert [site["id"] for site in plan] == [FIRST]
    (message,) = caplog.messages
    assert "not planned" in message and SECOND in message and FIRST in message


def test_a_finished_twin_does_not_count_as_this_sites_short(assets, monkeypatch, caplog):
    _export(monkeypatch, _site(FIRST, "Temple of Hera"))
    (assets / "temple-of-hera" / "audit.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(cli.shorts_audit, "read_audit", lambda path: {"ok": True})
    assert _candidates(monkeypatch, (FIRST, "Temple of Hera")) == []
    assert not caplog.messages  # this site's own short passed
    assert _candidates(monkeypatch, (SECOND, "Temple of Hera")) == []
    (message,) = caplog.messages
    assert "not planned" in message and SECOND in message and FIRST in message


def _run_pipeline(monkeypatch, assets, args: Namespace) -> tuple[int, list[list[str]]]:
    commands: list[list[str]] = []

    def run_module(command, log):
        commands.append(command)
        return True

    def record(targets, *_args):
        for _, out in targets:
            out.mkdir(parents=True)
            for scene in cli.RECORD_SCENES.split(","):
                (out / f"{scene}.mp4").write_bytes(b"take")
        return True

    monkeypatch.setattr(orchestrator, "_run_module", run_module)
    monkeypatch.setattr(orchestrator, "record_session", record)
    monkeypatch.setattr(orchestrator, "RECORD_GATHER_S", 0.05)
    return cli.run_pipeline_cmd(args), commands


def test_the_pipeline_builds_the_planned_site_not_its_namesake(assets, monkeypatch):
    """`--name` takes the best card of that name, which can be a site the plan left out."""
    monkeypatch.setattr(
        cli, "batch_candidates", lambda tier, limit: [{"id": SECOND, "name": "Temple of Hera"}]
    )
    code, commands = _run_pipeline(
        monkeypatch, assets, Namespace(names_file=None, limit=1, tier_min=4)
    )
    assert code == 0
    # Only the preparation looks the site up. Render and audit read the directory it exported.
    assert [command[1:3] for command in commands] == [
        ["--site-id", SECOND],
        ["--name", "Temple of Hera"],
        ["--name", "Temple of Hera"],
    ]


def test_a_names_file_still_selects_by_name(assets, monkeypatch):
    names = assets / "names.txt"
    names.write_text("Temple of Hera\n", encoding="utf-8")
    code, commands = _run_pipeline(monkeypatch, assets, Namespace(names_file=str(names)))
    assert code == 0 and len(commands) == 3
    assert all(command[1:3] == ["--name", "Temple of Hera"] for command in commands)


def test_two_names_with_one_directory_stop_before_any_work(assets, monkeypatch):
    names = assets / "names.txt"
    names.write_text("Temple of Hera\nPaestum\nTemple of (Hera)\n", encoding="utf-8")
    started = []
    monkeypatch.setattr(orchestrator, "_run_module", lambda command, log: started.append(command))
    with pytest.raises(ValueError, match=r"Temple of Hera.*Temple of \(Hera\)"):
        cli.run_pipeline_cmd(Namespace(names_file=str(names)))
    assert not started
