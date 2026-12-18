# Radar publication and acceptance

The public Radar lists open Lyra candidates and published discoveries. Only a reviewed site can enter the extra layer on the main globe. Originals retain their IDs and editorial content. A new reviewable source for an existing site belongs to that site's detail.

## Before activating the layer

1. Test the API and worker with the same schema and Git revision in isolation. Apply migration `0032_radar_publication.sql` before starting these versions. Check that the API and Lyra images both include the actual Git LFS content of `data/boundaries/countries.geojson`. A pointer cannot verify a country.
2. Run `python -m pipeline.lyra.radar_monitor` in the intended environment with a read-only connection. Compare effective and default channel settings. The report shows observed timestamps and cannot measure mentions inside discarded transcript segments. Compare against original transcripts before extending paid processing.
3. Reconcile existing Lyra rows using the read-only query below. Check the underlying decision, matching evidence, country, site ID, visibility and any active snapshot. Publication is opt-in for historical records. A count difference alone establishes no error.
4. Check an existing reviewed case as a guest and as a founder. Verify direct links on desktop and a phone, including the first load, tab return, and a return from offline mode. Observe the time from the approval commit to a visible point separately from the time since upload. The target for connected clients is five minutes at the 95th percentile from approval. An ingestion cycle, missing transcript or pending human review can extend the overall time.
5. The public deployment requires separate approval. Keep evidence sheets and private logs out of the web root.

```sql
BEGIN READ ONLY;
SELECT s.id, s.name, s.scope_status, c.id AS contribution_id, c.enrichment_status,
       p.id AS proposal_id, p.status AS proposal_status, pin.snapshot_date,
       rp.published_at, rp.withdrawn_at, h.contribution_id IS NOT NULL AS on_hold,
       visible.id IS NOT NULL AS visible_before_coordinate_check
FROM unified_sites s
LEFT JOIN user_contributions c ON c.promoted_site_id = s.id
LEFT JOIN site_proposals p ON p.promoted_site_id = s.id
LEFT JOIN source_version_pins pin ON pin.source_id = s.source_id
LEFT JOIN radar_publications rp ON rp.site_id = s.id
LEFT JOIN radar_location_holds h ON h.contribution_id = c.id AND h.resolved_at IS NULL
LEFT JOIN radar_visible_sites visible ON visible.id = s.id
WHERE s.source_id = 'lyra'
ORDER BY s.id, c.id, p.id;
ROLLBACK;
```

## Review and withdrawal

- A founder can attest one scholarly or register entry, or two reliable independent sources. Specify a locator and the underlying publication for each entry. Reuploads, syndicated copies and articles sharing an original report have the same origin. The review is bound to the candidate fields and linked news items. The worker rechecks scope, coordinates, duplicates, identity, score and the linked stories before publication.
- A timestamp of zero is an explicit reference. A missing timestamp remains an unconfirmed lead. The story must be publicly scored and affirmatively verified. A skipped verification does not count. A new timestamp in the same video adds a reference without generating a second site/video event.
- A location hold requires a separate individual review. Keep it open until the name, country, coordinate pair and original sources have been checked and the correction approved. Record the reviewer, reviewed version and resolution time with the individual correction. Recheck the resulting position before publication. No batch release is part of this procedure.
- A changed review version returns HTTP 409. Reload and examine the linked case before deciding. A rejection takes precedence over a prior publication. A withdrawn or retired site disappears from the live layer. A pinned source cannot receive live replacements.
- To disable only the new default layer, set `RADAR_GLOBE_ENABLED=0` on all API instances and restart those instances. Active visitors check every two minutes and on tab return. The flag is separate from the database revision. It leaves the review history, regular Radar and the ingestion worker intact.

## Reproducible local checks

Use an empty disposable PostgreSQL database for the SQL examples. The fixture creates real table names. It must never be applied to a project database. Run these files in order with SQL errors treated as failures.

1. `tests/pipeline/radar_publication_fixture.sql`
2. `migrations/0032_radar_publication.sql`
3. `tests/pipeline/radar_publication_assertions.sql`

The assertions cover a repeated video, distinct namesakes, a new source for an existing site, a new site, rejection, withdrawal, linked proposal decisions, merges, holds and snapshot pins. Test the geography distance on PostGIS as well. The points at 85° N on 179.99° E and 179.99° W must lie within ten kilometres.

Run the remaining tests from the project root and the frontend directory respectively.

```sh
python -m pytest -m "not integration and not live_llm" -q
cd ancient-nerds-map
npm run test -- radar searchTyping
npm run type-check
npm run build
npm run build:ssr
```
