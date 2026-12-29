# Theo publication contract

Use this with [STUDIO.md](STUDIO.md) for a paper or an episode. Check the live worker
state only if the task authorizes that access. The switch `THEO_WORKER_DISABLED=1` idles
the worker. The owner controls it. The operator starts the weekly paper session manually
through `/theo-write`. Studio work runs on the workstation, including the
`studio-video` and `studio-casefile` workflows under `.claude/skills/`.

## From request to dossier

Theo runs convergence through moderation. `pipeline/lyra/handlers/dossier.py` persists
research artifacts, `archive_completion.py` archives the sources cited by moderated
claims, and the dossier manifest is written last. This includes Wikipedia, DOI landing
pages, PDFs and news video transcripts. For TDM-reserved sources, store the reservation
without the body. A completed research run has status `researched` and a dossier summary
with an unset title. A paper is public only if `is_public` and `status = 'completed'`.
Do not revive the retired paper-writing handlers or run the orchestrator without a request.

Consult `api/services/theo_config.py` for the batch budget share, estimated duration and
unwritten dossier cap. The duration uses the last research runs when available.
`pipeline/lyra/archive_completion.py` owns the archive timeout and concurrency. Keep the
archive timeout below the worker stall guard. Keep model usage inside the owner's quota.
Use the actual model and its supported thinking mode. Remaining time is not a token count.

The server-side modules run inside the API image on the VPS. The production credentials
stay there. The following are module arguments, not permission to connect or write.

| Module | Request | Result |
| --- | --- | --- |
| `pipeline.lyra.theo_dossier` | `list` | JSON array, oldest first |
| `pipeline.lyra.theo_dossier` | `export ID [--texts cited\|all]` | Cited texts by default, all on request. Older runs can export stage artifacts with `legacy`. |
| `pipeline.lyra.theo_publish` | `--dry-run` or `--apply` | Initial publication bundle on stdin |
| `pipeline.lyra.theo_publish` | `--correct [--dry-run]` | Correction envelope on stdin |
| `pipeline.lyra.theo_publish` | `--patch-images [--dry-run]` | Replacement image blocks and updated image records |
| `pipeline.lyra.theo_publish` | `--register-video [--dry-run]` | Video details and optional poster |

Use a canonical lower-case request UUID. Dossier exits 0 for success, 1 for an absent
or incomplete dossier, and 2 for a bad ID. Use the Studio publishing commands for the
workspace and attachment checks. A Studio dry run may upload images to the server.

## Preserve evidence and text

Use the published `content` from `GET /api/v1/research/{slug}` to edit a public paper.
An old local draft may differ. The writer prepares `draft.md`, `paper_meta.json` and
`evidence.json`. Number the claims, export and check them, import the results and do
the same for pictures. Check the current bundle and its attachments before publication.
Follow [the defect rules](../reports/theo-paper-defects-2026-10-04.md) and
[the gate map](../reports/theo-paper-defects-2026-10-04-response.md).
A citation must support its own sentence against the archived source text. A sentence
with no verifiable content is undecidable. Check picture evidence locally and check
the stored text on the server for reachable pictures and unverified markers.

Only `theo_publish` may change journalled papers. See
`pipeline/lyra/theo_publishing.py::JOURNALLED_PAPER_SQL`. Maintenance tools must skip
these rows and refuse explicit selection. Approval cannot republish a public paper.
Every correction reruns the gates. Preserve each evidence ID unless the correction
log names it. Recompute undefined title terms from the whole served text.

| Intent | Procedure |
| --- | --- |
| Log only | Append `corrections_append` entries. |
| Text correction | Send `report` and optionally `evidence`. For a full rewrite set `rewrite: true` and omit `evidence` and `result`. Record the writer and disclosure. |
| Republish | Use `paper correct --republish` with `result`, never an initial publish. Preserve slug, date and publisher. A fresh `dossier_request_id` must be researched and closes as cancelled in the same transaction. |
| D60 changes | Change verified image records, a landscape hero of at least 600 px from the paper, the card or evidence anchors. New anchors need new IDs. These edits may accompany `report` but not `result`. No new writer or owner notice for a small correction. |
| Replace pictures | Use `paper patch-images` with the complete image records and finished Markdown blocks. Preserve the rest of the text byte for byte. |
| Link video | After the owner's manual upload, use `episode register-youtube`. The standalone `paper register-video` covers the paper step after a failed apply. |

## Read the outcome before retrying

The publication journal `theo_paper_publications` holds one row in the same transaction as
each committed write. No dry run creates a row. Its `bundle_sha256` covers the exact stdin
bytes. `_already_applied` compares the **newest row for the paper** with both the action
and the hash. An immediate identical retry returns the existing journal ID while the
paper is public. If the paper was withdrawn in the meantime, the same bytes are refused with
exit 1 (gate `status`), nothing is written and the paper stays private. Publishing it again is
the owner's decision and needs a changed bundle or Publish on the Theo page. After another
write, the original request could write again. Read the journal first.

| Exit | Meaning and response |
| --- | --- |
| 0 | Read `PublishOutcome`, including the journal ID and any failed side effects. |
| 1 | A gate failed. Correct the input and rerun checks. |
| 2 | Invalid input. Check the envelope and request ID. |
| 3 | Conflict, nothing committed by this attempt. Read the current state and check again. |
| 4 | Committed, re-read differs. Side effects were not run. Follow recovery. |

For a timeout, missing JSON, exit 4 or another uncertain outcome, use the adoption
procedure in [Studio recovery](STUDIO.md#7-recovery). Check the journal and stored state
before another write. A matching committed row is proof of the write. A null side-effect
record does not prove that indexing, cache invalidation or notices completed.
The owner sees `dossier_ready` for batch research and `paper_published` for publication,
full republish or rewrite in the thinking log. A configured webhook enables Discord.
