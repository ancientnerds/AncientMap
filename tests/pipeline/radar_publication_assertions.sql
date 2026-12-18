-- Run after migration in the disposable fixture database.
BEGIN;
INSERT INTO news_items(id,site_id,site_name_extracted,video_id,timestamp_seconds,radar_verified) VALUES
  (10,NULL,'New','video',42,true),
  (11,NULL,'New','next',10,true),
  (12,'00000000-0000-0000-0000-000000000001','Original','video',0,true),
  (13,'00000000-0000-0000-0000-000000000001','Original','video',0,true),
  (14,'00000000-0000-0000-0000-000000000001','Original','next',NULL,true),
  (15,'00000000-0000-0000-0000-000000000001','Original','next',6,false);
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_visible_sites)=1;
    ASSERT (SELECT count(*) FROM radar_evidence_events)=1;
END $$;
UPDATE user_contributions SET enrichment_status='promoted',
 promoted_site_id='00000000-0000-0000-0000-000000000002' WHERE id='10000000-0000-0000-0000-000000000001';
UPDATE news_items SET timestamp_seconds=timestamp_seconds;
COMMIT;
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_publications)=1;
    ASSERT (SELECT count(*) FROM radar_visible_sites)=2;
    ASSERT (SELECT count(*) FROM radar_evidence_events)=2;
    ASSERT (SELECT count(DISTINCT site_id) FROM radar_visible_evidence)=2;
    ASSERT (SELECT site_id IS NULL FROM news_items WHERE id=11);
    ASSERT (SELECT revision FROM radar_revision)=2;
END $$;
BEGIN;
UPDATE radar_publications SET withdrawn_at=now();
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_visible_sites)=1;
    ASSERT (SELECT count(DISTINCT site_id) FROM radar_visible_evidence)=1;
END $$;
ROLLBACK;
BEGIN;
UPDATE unified_sites SET scope_status='retired' WHERE source_id='lyra';
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_visible_sites)=1;
END $$;
ROLLBACK;
BEGIN;
INSERT INTO source_version_pins VALUES ('lyra',current_date);
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_visible_sites)=1;
END $$;
ROLLBACK;
DO $$ BEGIN ASSERT (SELECT revision FROM radar_revision)=2; END $$;
