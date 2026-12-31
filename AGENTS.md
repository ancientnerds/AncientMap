# AncientMap

Ancient Nerds maps archaeological sites and publishes stories, journals and research.
Work from the current checkout. Read the main checkout's project memory and the relevant
entries. The newest owner decision wins. Answer Martin in German. Write repository text in English.

## Where to work

| Area | Entry points |
| --- | --- |
| Browser | `ancient-nerds-map/`, React, Three.js and Mapbox. Each page has an HTML entry, a `src/*Main.tsx` and an input in `vite.config.ts`. |
| Server rendering | `api/routes/*_html.py` → `api/seo_shell.py` → `api/ssr_client.py` → `ancient-nerds-map/ssr/server.mjs` → `src/entry-server.tsx` → `src/seo/registry.tsx`. |
| API | `api/main.py` mounts FastAPI routers. See `api/services/`, `api/cardgame/` and `api/boot_schema.py`. |
| Data | `pipeline/database.py` holds the shared PostgreSQL/PostGIS models. See `migrations/`, `pipeline/connectors/`, `pipeline/ingesters/` and `pipeline/static_exporter.py`. Redis caches, Qdrant indexes. |
| News and research | `pipeline/lyra/orchestrator.py` runs Lyra. `scripts/run_theo_worker.py` runs Theo in the API image. |
| Workstation | `pipeline/studio/` and `video/` produce papers and episodes. `ancient-nerds-map/video/` is the separate recorder. |
| Tests and operations | `tests/`, frontend and renderer tests, `scripts/`, `docs/procedures/`, `.githooks/` and `.github/workflows/ci.yml`. |

## Local verification

Run `./scripts/check.sh` from Git Bash or a POSIX shell. On Windows from PowerShell use
`& 'C:\Program Files\Git\bin\bash.exe' ./scripts/check.sh`. See
[development and release checks](docs/procedures/DEVELOPMENT.md) for setup, focused tests,
the security scans, private PostgreSQL tests and deployment checks.

- Use the repository `.venv/Scripts/python.exe` (`.venv/bin/python` on Unix) and each project's
  lockfile. A linked checkout can use the main checkout's interpreter. Never junction shared
  folders into a worktree or point `output/` at another checkout. Preserve other sessions' work.
- Run pytest with `-q -rs --timeout 90 -m "not integration and not live_llm"` for local unit tests.
  Report skips and checks that did not run. Never run integration tests against production.
- For a code audit follow [CODE_AUDIT.md](docs/procedures/CODE_AUDIT.md) through repairs and
  confirmation. A database audit follows [ENRICHMENT_AUDIT.md](docs/procedures/ENRICHMENT_AUDIT.md).
  Judge each site against sources individually. Never batch-apply unreviewed corrections.
- Read [PROJECT_LESSONS.md](docs/procedures/PROJECT_LESSONS.md) before deployment, database work
  or frontend plumbing. Check the actual code when historical notes disagree.

## Changes and boundaries

- Diagnose the cause first. Do not invent missing values, suppress failures or add fallback
  endpoints or renderers. Preserve intentional safe states. Keep one definition for a rule,
  reuse helpers and update both sides of deliberate mirrors. Reproduce a bug before fixing it.
- Verify a new connector with curl first. Check the actual response format, access and bot
  protection. Respect refusals. For a dead, protected or inaccessible service set
  `available = False` with an accurate `unavailable_reason`. Never fake an empty result.
- Keep existing design, business decisions and model settings unless the owner changes them.
  Before changing API parameters check the frontend callers. Check all readers before changing
  schema. Keep server authorization, row locks, grant idempotency and webhook verification.
- `pipeline/` ships in two images. Lyra has no `api`, `markdown` or `nh3`. Keep shared code under
  `pipeline/`. Test optional API availability with `find_spec("api")` at the top level.
  Never grow the import-linter exceptions without an architecture decision.
- Serve indexed pages through the SSR sidecar. A failed sidecar gives 502. Keep browser storage
  out of render paths and include server routes in the PWA exclusions. Use `fullPage` for SEO-only
  behavior. Check both story views when a change affects their shared behavior.
- Edit the Python sources of generated data, then run `pipeline/generate_shared_data.py`.
  Use `scripts/build_globe_layers.py` for the globe manifest and coast/border tiers instead.
  Export only to repository-root `public/data/`. `ancient-nerds-map/public/data/`
  must not exist.
  `enabled` controls active sources. Only `ancient_nerds` is visible by default.

## Data, safety and deployment

- The VPS owns production data. Never start the compose stack locally, use production as
  a test fixture or treat a local database as a second source of truth. Keep secrets in their
  store. Refer to them by name only, including in logs and agent handoffs.
- Get the owner's authorization before production writes, publishing, sending externally,
  switching a live system, spending money, destructive actions or deploying. A command in a
  runbook grants no permission. A push to `main` deploys. A manual CI run on `main` does too.
- Never truncate `unified_sites` or cascade-delete it. Restrict deletions by `source_id`.
  Protect `ancient_nerds`, community and Lyra data. Foreign keys to sites use `SET NULL`
  except for site-owned rows. Register any new exception in `api/boot_schema.py` and
  `tests/api/test_fk_policy_exemptions.py`. Compare `name_normalized` using the database key.
- Add a new numbered SQL migration for a schema change. Applied filenames never rerun.
  `create_all_tables()` cannot add columns. Use `pipeline/utils/boot_ddl.py` for boot DDL.
  Lyra commits its boot migrations together. A failure rolls back the batch.
- Journal production changes. Serialize remediation writes with `scripts/remediation/write_slot.py`.
  Recount after commit. Rebuild through `api.services.rebuild_static` under its lock, as the
  application user, then check the served export with `scripts/remediation/static_export_check.py --curated`.
- Before a release, review the complete outgoing diff and run CI on the work branch first.
  Keep the main push lock, hooks, LFS forwarding and all blocking gates. Never bypass them,
  force-push or reset or amend shared branches. Use LF and stage executable scripts as `100755`.
  Verify both running APIs, frontend commit and rendered pages after an authorized deployment.
  Preserve the database volume, cached frontend assets and a busy Theo worker.

## Site remediation

- The `remediation_change_log` database table is the live record. Read
  `output/remediation/GOAL_2026-12-21.md`, `GOAL_STATE_2026-12-21.md` and section 1 of
  `OWNER_LIST_2026-12-21.md` in that folder before resuming. Use `scripts/remediation/goal_status.py`.
- Follow the date, text, provenance, image and scope decisions in those records. Match an epoch
  to its period band. Respect D58's regional cutoffs and hold undecided boundary cases.
  Card descriptions live in the database. Keep journal history and review agent remarks.
- Model judgments go through `scripts/remediation/opus_handoff.py` and `roles.py`.
  D159 assigns new answers to `claude-opus-5-6`. Use the role's current model and preserve each
  historical stamp. Honor owner moves without recalibrating. No MiniMax, DeepSeek, Pi or
  opencode judgments for these repairs. Never misstate a model in an answer or public disclosure.
  Answer in a Claude Code agent session. Do not call a model API from the repair code.
  For a brief without a role follow `roles.ROLELESS_MODEL`.

## Theo and Studio

- Read [the publication contract](docs/procedures/THEO_PUBLISHING.md) and
  [STUDIO.md](docs/procedures/STUDIO.md) before working on papers or video. Keep Theo's
  worker switch under owner control. Theo researches only. Store the dossier manifest last.
  A public paper requires both `is_public` and `status = 'completed'`. Never auto-publish.
- Keep TDM reservations and verify citations against the archived source text. Preserve
  evidence IDs. Change journalled papers only through `theo_publish`. Use corrections on
  public papers, `patch-images` for pictures. Check the journal before retrying an unknown
  outcome. Even a studio publication dry run can upload files. Keep owner notices and
  AI disclosure accurate. Discord notices require the configured webhook.
- Studio runs on the owner's workstation in a MiniMax Code session. Use the tracked
  `.claude/skills/`, the session's judgments and the checked handoffs. Use the model,
  effort, quota and concurrency rules in `pipeline/studio/mcode.py` for one `mcode exec`
  per task. No autonomous LLM calls from studio code. Keep the 10% weekly-plan stop and
  tree guard. Voice costs money and needs quota. Real renders write to the ledger.
  Of the Studio modules only the ledger CLI runs in the API image.

```
./.venv/Scripts/python.exe -m pipeline.studio paper   {list,pull,number,check,claims-export,claims-import,images-export,images-import,bundle,publish,correct,patch-images,register-video}
./.venv/Scripts/python.exe -m pipeline.studio episode {init,markers-export,markers-import,check,review,voice,capture,timeline,render,thumbnail,package,register-youtube}
```

- Pin all renderer dependencies and all Remotion packages to matching versions. Regenerate
  the registry with `npm run registry`. Keep glyph mirrors in step. Draw only brand glyphs
  including uppercase forms, match spoken and displayed words and enforce the four-second
  still limit. Lighting up a pin does not count as a picture change.
- Every GPU workload must prove NVIDIA RTX 3080 (CUDA/NVENC index 0). Never use AMD or software
  rendering. Use HEVC for headless captures. Record the renderer and cancel on crashed or
  externally closed pages. Refresh the checkout's site export before captures.
- The checked facts of our films reach the database through `POST /api/studio/knowledge` once the
  owner approved the text. Follow [FILM_KNOWLEDGE.md](docs/procedures/FILM_KNOWLEDGE.md). Name the
  original source, never our film. A site page changes only with his yes to the proposal.
- Prove GPU, capture and smoke render locally before release. Only the owner releases the final
  package. Upload manually, then register the video in the ledger and attach it to the paper.
