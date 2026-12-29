# Video pipelines

| Product | Entry point | Manual |
| --- | --- | --- |
| Site shorts: one vertical teaser per site, MiniMax narration, ffmpeg | `python -m pipeline.video` | [design](superpowers/specs/2026-09-16-site-shorts-prototype-design.md) |
| Long YouTube episodes, rendered with Remotion in `video/` | `python -m pipeline.studio episode` | [STUDIO.md](procedures/STUDIO.md) |

## Site shorts ledger

Every rendered short is recorded in the `site_shorts` ledger (migration 0021,
`pipeline/video/shorts_ledger.py`): card text + sha256, images on screen, voice, commit and the
video's sha256, keyed by site id. The render step writes it and fails without it; the renders
made before the ledger are entered by `scripts/backfill_site_shorts_ledger.py --apply`. A row
starts as `withdrawn` when the site is retired at write time (its `scope_status`, read in the
insert's transaction), otherwise as `rendered` - never by a period guess. A site retired later
keeps its `rendered` row, so publishing must check the site's scope then. Neither the batch
nor `short --site`/`--name` exports a retired site (E4, migration 0020).

## Retired: the weekly journal video

A planned "This Week in Archaeology" video turned the weekly article into a narrated YouTube video.
It never ran in production. Its orchestrator became the site-shorts pipeline on 2026-09-17
(`465415e`), and the studio renderer replaced its Remotion project in `video/`. The script adapter,
the ElevenLabs voiceover, the asset collector and the timeline builder were deleted on 2026-12-29 by
owner decision. Git history before that date holds them and their description in this file.

`pipeline/video/distributor.py`, its YouTube upload step, is still in the package. Nothing runs it
and nothing writes its input any more. Studio episodes are uploaded by hand (STUDIO.md).
