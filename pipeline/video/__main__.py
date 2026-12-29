"""CLI: build, audit and batch site shorts.

    python -m pipeline.video short --name "Machu Picchu" [--voice ID] [--steps …]
    python -m pipeline.video audit --name "Machu Picchu"
    python -m pipeline.video batch --limit 10            # plan only
    python -m pipeline.video batch --limit 10 --go       # run, guarded by MiniMax quota

Steps run in order export → images → select → tts → record → render; each reads
what the previous one wrote into `video-assets/shorts/<slug>/`. `export` (and the
plan of `batch` and `pipeline`) reads the database, `render` writes its ledger row
there. `record` drives the Puppeteer recorder (`npm run video:record`, headless
Chrome on the NVIDIA, 13–20 min) for the two globe clips.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

from pipeline.database import get_session
from pipeline.lyra.minimax_shared import probe_minimax_quota
from pipeline.utils.public_sites import not_retired
from pipeline.utils.slugs import slugify
from pipeline.video import (
    shorts_audit,
    shorts_credits,
    shorts_export,
    shorts_images,
    shorts_ledger,
    shorts_render,
    shorts_select,
    shorts_tts,
)
from pipeline.video.orchestrator import RECORD_SCENES, install_clips, run_pipeline

ALL_STEPS = ("export", "images", "select", "tts", "record", "render")
RECORDER_DIR = Path(__file__).resolve().parents[2] / "ancient-nerds-map"
RECORDER_API_TARGET = "https://ancientnerds.com"  # site dots + labels from prod, no local DB
RECORD_ATTEMPTS = 2  # the globe-ready poll times out now and then (DNS/proxy hiccup)
RECORD_TIMEOUT_S = 30 * 60  # both takes normally finish in 13–20 min (a 9-s return is the longest)
RECORD_STOP_TIMEOUT_S = 60
MIN_SITE_IMAGES = 6  # fewer Commons images cannot yield MIN_STILLS good stills
QUOTA_PROBE_RETRIES = 30  # x QUOTA_PROBE_RETRY_S = half an hour of network trouble
QUOTA_PROBE_RETRY_S = 60


def _parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="python -m pipeline.video")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("short", help="build one site short")
    who = s.add_mutually_exclusive_group(required=True)
    who.add_argument("--site-id")
    who.add_argument("--name", help="exact site name; highest-rarity card wins")
    s.add_argument("--voice", default=shorts_tts.DEFAULT_VOICE)
    s.add_argument("--speed", type=float, default=shorts_tts.DEFAULT_SPEED)
    s.add_argument("--images", type=int, default=40, help="max images to download")
    s.add_argument(
        "--no-vlm",
        action="store_true",
        help="select by aspect + hash only (no MiniMax VLM judgement)",
    )
    s.add_argument("--steps", default=",".join(ALL_STEPS))
    s.add_argument(
        "--music",
        default=str(default_music()) if default_music() else None,
        help="music bed (default: the single file in video-assets/music/)",
    )
    s.add_argument(
        "--music-start",
        type=float,
        default=music_start_default(),
        help="seconds into the music bed to start from (default: video-assets/music/music.json)",
    )
    s.add_argument(
        "--flash",
        default=str(default_flash()) if default_flash() else None,
        help="camera click on every still start (default: video-assets/sfx/flash.*)",
    )
    s.add_argument(
        "--whoosh",
        default=str(default_whoosh()) if default_whoosh() else None,
        help="whoosh on the zoom-in and the return flight (default: video-assets/sfx/whoosh.*)",
    )
    s.add_argument(
        "--record-scenes",
        default=RECORD_SCENES,
        help="recorder scenes for the record step (e.g. short-return only)",
    )

    a = sub.add_parser("audit", help="measure a rendered short and write audit.json")
    who_a = a.add_mutually_exclusive_group(required=True)
    who_a.add_argument("--site-id")
    who_a.add_argument("--name")

    b = sub.add_parser("batch", help="run many sites, guarded by the MiniMax quota")
    b.add_argument("--limit", type=int, default=10)
    b.add_argument("--tier-min", type=int, default=4, help="lowest rarity tier to include")
    b.add_argument("--go", action="store_true", help="actually run (default: print the plan)")
    b.add_argument("--min-5h", type=int, default=30, help="pause below this 5-hour %% remaining")
    b.add_argument(
        "--min-weekly", type=int, default=20, help="pause below this weekly %% remaining"
    )
    b.add_argument("--pause-min", type=int, default=30, help="minutes to wait when paused")
    b.add_argument("--voice", default=shorts_tts.DEFAULT_VOICE)
    b.add_argument("--speed", type=float, default=shorts_tts.DEFAULT_SPEED)

    p = sub.add_parser(
        "pipeline",
        help="prepare, record and render many sites with the stages overlapping",
    )
    who_p = p.add_mutually_exclusive_group(required=True)
    who_p.add_argument("--names-file", help="one site name per line")
    who_p.add_argument("--limit", type=int, help="take the next N sites like `batch` would")
    p.add_argument("--tier-min", type=int, default=4, help="lowest rarity tier for --limit")

    sub.add_parser("report", help="aggregate every audit.json into a markdown report")
    return ap.parse_args(argv)


DB_ATTEMPTS = 3
DB_RETRY_WAIT_S = 15.0


def _site_dir_from_id_or_name(args: argparse.Namespace) -> tuple[dict, Path]:
    """Export from the database; a dropped SSH tunnel is retried a few times
    (the tunnel loop reconnects within seconds), anything else propagates."""
    from sqlalchemy.exc import OperationalError

    for attempt in range(1, DB_ATTEMPTS + 1):
        try:
            with get_session() as session:
                site_id = args.site_id or shorts_export.resolve_site_id(session, args.name)
                site = shorts_export.export_site(session, site_id)
            return site, shorts_export.site_dir(site)
        except OperationalError as exc:
            if attempt == DB_ATTEMPTS:
                raise
            logging.warning(
                "database unreachable (attempt %d/%d): %s",
                attempt,
                DB_ATTEMPTS,
                str(exc).splitlines()[0][:120],
            )
            time.sleep(DB_RETRY_WAIT_S)
    raise AssertionError("unreachable")


def _exported_site_dir(args: argparse.Namespace) -> Path:
    """Locate a previous export by name (slug) or by site id (scan site.json files). Names
    can share a slug and a renamed site leaves its old directory behind: neither is guessed."""
    if args.name:
        site_dir = shorts_export.ASSETS_ROOT / slugify(args.name)
        if not (site_dir / "site.json").exists():
            raise SystemExit(
                f"no export for {args.name!r} at {site_dir}; run the export step first"
            )
        held = shorts_export.load_site_json(site_dir / "site.json")["name"]
        if held != args.name:
            raise SystemExit(f"{site_dir} holds {held!r}, not {args.name!r}; run the export step")
        return site_dir
    found = [
        export.parent
        for export in sorted(shorts_export.ASSETS_ROOT.glob("*/site.json"))
        if shorts_export.directory_owner(export.parent) == args.site_id
    ]
    if not found:
        raise SystemExit(f"no export for site id {args.site_id}; run the export step first")
    if len(found) > 1:
        raise SystemExit(
            f"site id {args.site_id} has several exports: {', '.join(d.name for d in found)}; "
            "move the outdated ones away"
        )
    return found[0]


def _select(site: dict, site_dir: Path, use_vlm: bool) -> None:
    images = json.loads((site_dir / "images.json").read_text(encoding="utf-8"))
    images = [i for i in images if shorts_credits.current_credit(i, site.get("images", []))]
    cands = [
        shorts_select.Candidate(
            image=img,
            width=int(img["width"]),
            height=int(img["height"]),
            dhash=shorts_select.hash_image(Path(img["local_path"])),
        )
        for img in images
    ]
    if use_vlm and cands:
        verdicts = shorts_select.judge_all(
            [Path(i["local_path"]) for i in images],
            site["name"],
            site["card_text"],
            [shorts_select.image_title(i) for i in images],
        )
        for cand, verdict in zip(cands, verdicts, strict=True):
            cand.verdict = verdict
    kept, rejected = shorts_select.select_stills(cands, require_verdict=use_vlm)
    if len(kept) < shorts_audit.MIN_STILLS:
        # fail here, before the voice and the 15-minute recording are spent
        raise RuntimeError(
            f"only {len(kept)} usable still(s) for {site['name']} ({len(rejected)} rejected)"
        )
    selection = {
        "stills": [
            {**c.image, "verdict": c.verdict, "score": round(shorts_select.score(c), 2)}
            for c in kept
        ],
        "rejected": [{"filename": c.image["filename"], "reason": why} for c, why in rejected],
    }
    (site_dir / "selection.json").write_text(
        json.dumps(selection, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    for c in kept:
        logging.info("keep  %5.2f %s", shorts_select.score(c), Path(c.image["local_path"]).name)
    for c, why in rejected:
        logging.info("drop  %-28s %s", why, Path(c.image["local_path"]).name)
    logging.info("%d stills selected, %d rejected", len(kept), len(rejected))


ASSETS = Path(__file__).resolve().parents[2] / "video-assets"
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".flac"}


def single_audio(directory: Path) -> Path | None:
    """The one audio file in `directory`, None when there are none or several."""
    tracks = sorted(p for p in directory.glob("*") if p.suffix.lower() in AUDIO_SUFFIXES)
    return tracks[0] if len(tracks) == 1 else None


def default_music() -> Path | None:
    return single_audio(ASSETS / "music")


def sfx(stem: str, directory: Path = ASSETS / "sfx") -> Path | None:
    """The sound effect `<stem>.<audio suffix>` in video-assets/sfx/, if present."""
    hits = sorted(p for p in directory.glob(f"{stem}.*") if p.suffix.lower() in AUDIO_SUFFIXES)
    return hits[0] if hits else None


def default_flash() -> Path | None:
    return sfx("flash")


def default_whoosh() -> Path | None:
    return sfx("whoosh")


def music_start_default(directory: Path = ASSETS / "music") -> float:
    """Seconds into the music bed where it should start, from
    `music.json` next to the track ({"start_s": 25}); 0 without the file."""
    sidecar = directory / "music.json"
    if not sidecar.exists():
        return 0.0
    return float(json.loads(sidecar.read_text(encoding="utf-8"))["start_s"])


def record_clips(site_dir: Path, scenes: str = RECORD_SCENES) -> None:
    """Record the globe clips (`scenes`: comma-separated recorder scene names)
    with the Puppeteer recorder. Re-recording only `short-return` is the cheap
    path when a longer spoken name needs a longer return flight."""
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("npm not found on PATH; the recorder needs Node")
    cmd = [
        npm,
        "run",
        "video:record",
        "--",
        scenes,
        "--portrait",
        "--fps",
        str(shorts_render.FPS),
        "--input",
        (site_dir / "site.json").as_posix(),
    ]
    env = {**os.environ, "VITE_DEV_API_TARGET": RECORDER_API_TARGET}
    for attempt in range(1, RECORD_ATTEMPTS + 1):
        with tempfile.TemporaryDirectory(dir=site_dir) as tmp:
            logging.info("recording clips (attempt %d/%d)…", attempt, RECORD_ATTEMPTS)
            proc = subprocess.Popen(
                [*cmd, "--out", Path(tmp).as_posix()],
                cwd=RECORDER_DIR,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            try:
                stdout, _ = proc.communicate(timeout=RECORD_TIMEOUT_S)
            except subprocess.TimeoutExpired:
                # Kill the whole tree (npm → node → Chrome), then bound the pipe drain.
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                    capture_output=True,
                    check=True,
                    timeout=RECORD_STOP_TIMEOUT_S,
                )
                proc.communicate(timeout=RECORD_STOP_TIMEOUT_S)
                logging.warning("recorder killed after %d s without finishing", RECORD_TIMEOUT_S)
                continue
            if proc.returncode == 0 and install_clips(Path(tmp), site_dir / "clips", scenes):
                return
            tail = "\n".join((stdout or "").splitlines()[-6:])
            logging.warning("recorder failed or missed a clip (rc=%s):\n%s", proc.returncode, tail)
    raise RuntimeError(f"recording failed after {RECORD_ATTEMPTS} attempts for {site_dir.name}")


def run_short(args: argparse.Namespace) -> Path | None:
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    unknown = set(steps) - set(ALL_STEPS)
    if unknown:
        raise SystemExit(f"unknown steps: {sorted(unknown)}")

    if "export" in steps:
        site, site_dir = _site_dir_from_id_or_name(args)
        path = shorts_export.write_site_json(site)
        logging.info("exported %s → %s (%d images)", site["name"], path, len(site["images"]))
    else:
        # Later steps work offline from the exported site.json (no database).
        site_dir = _exported_site_dir(args)
        site = shorts_export.load_site_json(site_dir / "site.json")

    if "images" in steps:
        landed = asyncio.run(
            shorts_images.download_site_images(site, site_dir / "images", args.images)
        )
        (site_dir / "images.json").write_text(
            json.dumps(landed, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        logging.info("%d/%d images on disk", len(landed), min(args.images, len(site["images"])))
        code = shorts_export.country_code_for(site.get("country"))
        if code:
            logging.info("flag %s: %s", code, shorts_export.ensure_flag(code))
        else:
            logging.warning("no country code for %r: the short gets no flag", site.get("country"))

    if "select" in steps:
        _select(site, site_dir, use_vlm=not args.no_vlm)

    if "tts" in steps:
        shorts_tts.narrate(
            site["card_text"], site_dir / "narration.mp3", voice_id=args.voice, speed=args.speed
        )
        # The name is spoken on its own during the return flight; slower so it lands.
        # Its length decides how long the return flight is recorded (site-short.ts).
        site["name_audio_s"] = shorts_tts.narrate(
            shorts_tts.spoken_name(site["name"], site["country"], site["spoken_name"]),
            site_dir / "name.mp3",
            voice_id=args.voice,
            speed=args.speed - 0.07,
        )
        shorts_export.write_site_json(site)

    if "record" in steps:
        record_clips(site_dir, args.record_scenes)

    if "render" in steps:
        selection = json.loads((site_dir / "selection.json").read_text(encoding="utf-8"))
        # Derived from the country here (not the stored field) so older exports get a flag too.
        code = shorts_export.country_code_for(site.get("country"))
        video = shorts_render.render_short(
            site,
            selection["stills"],
            site_dir,
            voice_id=args.voice,
            flag=shorts_export.ensure_flag(code) if code else None,
            music=Path(args.music) if args.music else None,
            flash=Path(args.flash) if args.flash else None,
            music_start=args.music_start,
            whoosh=Path(args.whoosh) if args.whoosh else None,
        )
        record_render(site, site_dir, video, voice_id=args.voice)
        return video
    return None


def record_render(site: dict, site_dir: Path, video: Path, *, voice_id: str) -> None:
    """Write the render into the site_shorts ledger (migration 0021, plan 10.4).

    Part of the render step, not an afterthought: a video without its ledger row is
    exactly the untraceable short the ledger exists to prevent, so a failed write fails
    the step. voice_id is the one the description.txt names (render_short's voice_id).

    The row's status is the site's scope decision now, read in the insert's transaction: the
    render step works offline from a site.json exported earlier, and a site retired since
    then enters the ledger withdrawn.
    """
    commit = shorts_ledger.current_commit()
    with get_session() as session:
        status, reason = shorts_ledger.status_for(session, site["id"])
        row = shorts_ledger.row_for_render(
            site,
            site_dir,
            video,
            voice_id=voice_id,
            pipeline_commit=commit,
            rendered_at=datetime.now(UTC),
            status=status,
            status_reason=reason,
        )
        inserted = shorts_ledger.record(session, row)
    logging.info(
        "ledger: %s %s (%s)",
        "recorded" if inserted else "already had",
        video.name,
        row.status if not row.status_reason else f"{row.status}: {row.status_reason}",
    )


def quota_percentages() -> tuple[int, int]:
    """(5-hour remaining %, weekly remaining %) of the MiniMax 'general' plan."""
    q = probe_minimax_quota(force=True)
    general = next(
        (x for x in q.get("model_remains", []) if x.get("model_name") == "general"), None
    )
    if general is None:
        raise RuntimeError(f"MiniMax quota probe gave no 'general' model: {q}")
    return int(general["current_interval_remaining_percent"]), int(
        general["current_weekly_remaining_percent"]
    )


def batch_candidates(tier_min: int, limit: int) -> list[dict]:
    """Card-bearing sites of at least `tier_min` with at least MIN_SITE_IMAGES
    Commons images, best rarity first, that have no passing audit yet. A retired site
    (E4, migration 0020) is never planned: a short would advertise a page that is gone.
    A site whose directory belongs to another site is named in a warning and left out."""
    from sqlalchemy import text

    if limit < 0:
        raise ValueError("--limit must be non-negative")
    if limit == 0:
        return []
    with get_session() as session:
        rows = (
            session.execute(
                text(
                    "SELECT s.id::text AS id, s.name FROM unified_sites s "
                    "JOIN card_stats c ON c.site_id = s.id "
                    "WHERE c.rarity_tier >= :tier AND c.card_description IS NOT NULL "
                    "AND s.source_id = 'ancient_nerds' "
                    "AND " + not_retired("s") + " "
                    "AND (SELECT count(*) FROM wiki_images w "
                    "     WHERE w.site_id = s.id AND NOT w.is_excluded) >= :min_images "
                    "ORDER BY c.rarity_score DESC NULLS LAST, s.name"
                ),
                {"tier": tier_min, "min_images": MIN_SITE_IMAGES},
            )
            .mappings()
            .all()
        )
    out: list[dict] = []
    owners: dict[Path, str] = {}
    for row in rows:
        directory = shorts_export.ASSETS_ROOT / slugify(row["name"])
        if directory not in owners:
            owners[directory] = shorts_export.directory_owner(directory) or row["id"]
        if owners[directory] != row["id"]:
            logging.warning(
                "not planned: %s (%s), its directory %s belongs to site %s",
                row["name"],
                row["id"],
                directory,
                owners[directory],
            )
            continue
        audit = directory / "audit.json"
        if audit.exists() and shorts_audit.read_audit(audit)["ok"]:
            continue
        out.append(dict(row))
        if len(out) >= limit:
            break
    return out


def run_batch(args: argparse.Namespace) -> int:
    plan = batch_candidates(args.tier_min, args.limit)
    five_h, weekly = quota_percentages()
    logging.info(
        "MiniMax quota: 5h %d %%, weekly %d %% (pause below %d / %d)",
        five_h,
        weekly,
        args.min_5h,
        args.min_weekly,
    )
    for i, site in enumerate(plan, 1):
        logging.info("%2d. %s", i, site["name"])
    if not args.go:
        logging.info("plan only (%d sites); add --go to run", len(plan))
        return 0
    failures = 0
    for site in plan:
        probe_failures = 0
        while True:
            try:
                five_h, weekly = quota_percentages()
            except (RuntimeError, OSError) as exc:
                # transient DNS/TLS hiccups killed a 10-site run after one site (17.09.);
                # an unattended batch waits them out, but not forever
                probe_failures += 1
                if probe_failures > QUOTA_PROBE_RETRIES:
                    raise
                logging.warning(
                    "quota probe failed (%d/%d): %s — retrying in %d s",
                    probe_failures,
                    QUOTA_PROBE_RETRIES,
                    exc,
                    QUOTA_PROBE_RETRY_S,
                )
                time.sleep(QUOTA_PROBE_RETRY_S)
                continue
            if five_h >= args.min_5h and weekly >= args.min_weekly:
                break
            logging.warning(
                "quota low (5h %d %%, weekly %d %%) — pausing %d min",
                five_h,
                weekly,
                args.pause_min,
            )
            time.sleep(args.pause_min * 60)
        site_args = argparse.Namespace(
            site_id=site["id"],
            name=None,
            voice=args.voice,
            speed=args.speed,
            images=40,
            no_vlm=False,
            record_scenes=RECORD_SCENES,
            music=str(default_music()) if default_music() else None,
            music_start=music_start_default(),
            flash=str(default_flash()) if default_flash() else None,
            whoosh=str(default_whoosh()) if default_whoosh() else None,
            steps=",".join(ALL_STEPS),
        )
        try:
            run_short(site_args)
            ok, _, _ = shorts_audit.audit_site(shorts_export.ASSETS_ROOT / slugify(site["name"]))
            failures += 0 if ok else 1
        except Exception:
            logging.exception("site failed: %s", site["name"])
            failures += 1
    logging.info("batch done: %d sites, %d failed/failed-audit", len(plan), failures)
    return 1 if failures else 0


def run_pipeline_cmd(args: argparse.Namespace) -> int:
    """Overlapping stages (orchestrator.py): preparation and rendering run while
    the one browser records. Sites come from a file or from the batch plan."""
    site_ids = None
    if args.names_file:
        names = [
            line.strip()
            for line in Path(args.names_file).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    else:
        site_ids = {s["name"]: s["id"] for s in batch_candidates(args.tier_min, args.limit)}
        names = list(site_ids)
    if not names:
        logging.info("nothing to do")
        return 0
    logging.info("pipeline over %d site(s)", len(names))
    jobs = run_pipeline(
        names,
        log=shorts_export.ASSETS_ROOT / "pipeline-run.log",
        recorder_dir=RECORDER_DIR,
        api_target=RECORDER_API_TARGET,
        site_dir_for=lambda name: shorts_export.ASSETS_ROOT / slugify(name),
        site_ids=site_ids,
    )
    return 0 if all(job.ok for job in jobs.values()) else 1


def write_report() -> Path:
    """One markdown table over every audited site plus the rejection reasons."""
    rows: list[str] = []
    rejections: dict[str, int] = {}
    audited = sorted(shorts_export.ASSETS_ROOT.glob("*/audit.json"))
    for audit_path in audited:
        a = shorts_audit.read_audit(audit_path)
        m = a["measurements"]
        failing = ", ".join(c["name"] for c in a["checks"] if not c["ok"]) or "-"
        rows.append(
            f"| {m['site']} | {'PASS' if a['ok'] else 'FAIL'} | {failing} | {m['duration']:.1f} s | "
            f"{m['stills_used']}/{m['stills_kept']} (-{m['stills_rejected']}) | {m['lufs']:.1f} | "
            f"{m['loop_seam']:.1f} | {m['opening_frames']}/{m['return_frames']} |"
        )
        sel_path = audit_path.parent / "selection.json"
        if sel_path.exists():
            for r in json.loads(sel_path.read_text(encoding="utf-8"))["rejected"]:
                key = r["reason"].split(" (")[0].split("=")[0]
                rejections[key] = rejections.get(key, 0) + 1
    lines = [
        f"# Site-Shorts QA report - {len(audited)} sites",
        "",
        "| Site | Audit | Failing checks | Length | Stills used/kept (rejected) | LUFS | Loop seam | Opening/return frames |",
        "|---|---|---|---|---|---|---|---|",
        *rows,
        "",
        "## Rejection reasons across all selections",
        "",
        *[f"- {k}: {v}" for k, v in sorted(rejections.items(), key=lambda kv: -kv[1])],
        "",
    ]
    out = shorts_export.ASSETS_ROOT / "AUDIT-REPORT.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return out


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    args = _parse(sys.argv[1:] if argv is None else argv)
    if args.command == "short":
        out = run_short(args)
        if out:
            print(out)
        return 0
    if args.command == "audit":
        ok, _, _ = shorts_audit.audit_site(_exported_site_dir(args))
        return 0 if ok else 1
    if args.command == "pipeline":
        return run_pipeline_cmd(args)
    if args.command == "report":
        write_report()
        return 0
    return run_batch(args)


if __name__ == "__main__":
    raise SystemExit(main())
