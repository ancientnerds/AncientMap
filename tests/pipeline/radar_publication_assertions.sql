-- Run after migration in the disposable fixture database.
BEGIN;
INSERT INTO news_items(id,site_id,site_name_extracted,video_id,timestamp_seconds,radar_verified,post_text,significance) VALUES
  (10,NULL,'New','video',42,true,'A post',2),
  (11,NULL,'New','next',10,true,'A post',2),
  (12,'00000000-0000-0000-0000-000000000001','Original','video',0,true,'A post',2),
  (13,'00000000-0000-0000-0000-000000000001','Original','video',0,true,'A post',2),
  (14,'00000000-0000-0000-0000-000000000001','Original','next',NULL,true,'A post',2),
  (15,'00000000-0000-0000-0000-000000000001','Original','next',6,false,'A post',2);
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

-- A transcript check happens before scoring. A withheld or speculative story
-- must not create even a historical discovery event.
BEGIN;
INSERT INTO news_items(id,site_id,video_id,timestamp_seconds,radar_verified,post_text,significance,news_category)
SELECT id,'00000000-0000-0000-0000-000000000001','next',0,true,body,score,category
FROM (VALUES (16,'story',NULL,NULL),(17,'story',1,NULL),(18,NULL,3,NULL),
             (19,'story',3,'speculative'), (20,'story',3,'unverified')) AS t(id,body,score,category);
DO $$ BEGIN
    ASSERT NOT EXISTS (SELECT FROM radar_visible_evidence WHERE news_id>=16), 'unpublished story';
    ASSERT (SELECT count(*) FROM radar_evidence_events)=2, 'premature event';
END $$;
UPDATE news_items SET significance=2 WHERE id=16;
DO $$ BEGIN ASSERT EXISTS (SELECT FROM radar_visible_evidence WHERE news_id=16); END $$;
UPDATE news_items SET significance=1 WHERE id=16;
DO $$ BEGIN ASSERT NOT EXISTS (SELECT FROM radar_visible_evidence WHERE news_id=16); END $$;
ROLLBACK;

-- A rejected decision on either linked record beats the earlier publication.
BEGIN;
UPDATE user_contributions SET status='rejected' WHERE enrichment_status='promoted';
DO $$ BEGIN ASSERT (SELECT count(*) FROM radar_visible_sites)=1, 'rejected contribution'; END $$;
ROLLBACK;
BEGIN;
INSERT INTO site_proposals(id,contribution_id,status)
VALUES ('20000000-0000-0000-0000-000000000001','10000000-0000-0000-0000-000000000001','rejected');
DO $$ BEGIN ASSERT (SELECT count(*) FROM radar_visible_sites)=1, 'rejected proposal'; END $$;
ROLLBACK;

-- Only the reviewed item IDs are relinked. Existing curated links and
-- ambiguous IDs survive unchanged, including those already linked to Lyra.
BEGIN;
INSERT INTO unified_sites(id,source_id) VALUES
    ('00000000-0000-0000-0000-000000000004','wikidata');
INSERT INTO news_items(id,video_id,timestamp_seconds,radar_verified,post_text,significance,site_id)
VALUES (21,'next',0,true,'first',2,NULL),
       (22,'next',6,true,'external',2,'00000000-0000-0000-0000-000000000004'),
       (23,'next',7,true,'claimed twice',2,NULL),
       (24,'next',8,true,'lyra',2,'00000000-0000-0000-0000-000000000002');
INSERT INTO user_contributions(id,source,enrichment_status,enrichment_data)
VALUES ('10000000-0000-0000-0000-000000000005','lyra','enriched','{"news_item_ids":[23]}');
UPDATE user_contributions SET enrichment_status='matched',
    enrichment_data='{"news_item_ids":[21,22,23,24],"matched_site_id":"00000000-0000-0000-0000-000000000004",
      "review":{"action":"merge","site_id":"00000000-0000-0000-0000-000000000001"}}'
WHERE id='10000000-0000-0000-0000-000000000002';
DO $$ BEGIN
    ASSERT (SELECT count(*) FROM radar_visible_evidence WHERE news_id IN (21,22)
          AND site_id='00000000-0000-0000-0000-000000000001')=2, 'merge on existing site';
    ASSERT (SELECT site_id IS NULL FROM news_items WHERE id=23), 'ambiguous item';
    ASSERT (SELECT site_id='00000000-0000-0000-0000-000000000002' FROM news_items WHERE id=24);
    ASSERT (SELECT count(*) FROM radar_publications)=1, 'merge must not create a discovery';
END $$;
ROLLBACK;

-- Standalone proposals carry their own anchors. Both direct publication and
-- merge preserve an existing site link even if a proposal cites that story.
BEGIN;
INSERT INTO site_proposals(id,status) VALUES
    ('20000000-0000-0000-0000-000000000001','new'),('20000000-0000-0000-0000-000000000002','new');
INSERT INTO site_proposal_evidence(proposal_id,source_table,source_pk) VALUES
    ('20000000-0000-0000-0000-000000000001','news_items','11'),
    ('20000000-0000-0000-0000-000000000001','news_items','12'),
    ('20000000-0000-0000-0000-000000000002','news_items','15');
UPDATE site_proposals SET status='approved',promoted_site_id='00000000-0000-0000-0000-000000000003'
WHERE id='20000000-0000-0000-0000-000000000001';
UPDATE news_items SET site_id=NULL,radar_verified=true WHERE id=15;
UPDATE site_proposals SET status='merged',merged_into_site_id='00000000-0000-0000-0000-000000000001'
WHERE id='20000000-0000-0000-0000-000000000002';
DO $$ BEGIN
    ASSERT EXISTS (SELECT FROM radar_visible_evidence e JOIN radar_publications p USING(site_id)
                   WHERE news_id=11 AND e.first_seen=p.published_at), 'initial evidence timestamp';
    ASSERT (SELECT site_id='00000000-0000-0000-0000-000000000001' FROM news_items WHERE id=12);
    ASSERT EXISTS (SELECT FROM radar_visible_evidence WHERE news_id=15), 'proposal merge';
    ASSERT (SELECT count(*) FROM radar_publications)=2;
END $$;
ROLLBACK;

-- A linked proposal can be approved before the contribution is mirrored.
BEGIN;
UPDATE user_contributions SET enrichment_data='{"news_item_ids":[11]}'
 WHERE id='10000000-0000-0000-0000-000000000002';
INSERT INTO site_proposals(id,contribution_id,status,promoted_site_id) VALUES
  ('20000000-0000-0000-0000-000000000003','10000000-0000-0000-0000-000000000002',
   'approved','00000000-0000-0000-0000-000000000003');
UPDATE user_contributions SET enrichment_status='promoted',
 promoted_site_id='00000000-0000-0000-0000-000000000003' WHERE id='10000000-0000-0000-0000-000000000002';
DO $$ BEGIN
    ASSERT EXISTS (SELECT FROM radar_visible_evidence e JOIN radar_publications p USING(site_id)
                   WHERE news_id=11 AND e.first_seen=p.published_at), 'linked approval';
    ASSERT (SELECT count(*) FROM radar_publications)=2;
END $$;
ROLLBACK;

-- A hold on a linked contribution cannot be bypassed via a proposal.
BEGIN;
INSERT INTO radar_location_holds(contribution_id) VALUES ('10000000-0000-0000-0000-000000000002');
DO $$ BEGIN
    BEGIN
        INSERT INTO site_proposals(id,contribution_id,status,promoted_site_id)
        VALUES ('20000000-0000-0000-0000-000000000004','10000000-0000-0000-0000-000000000002',
                'approved','00000000-0000-0000-0000-000000000003');
        ASSERT false, 'hold bypassed';
    EXCEPTION WHEN raise_exception THEN
        ASSERT SQLERRM='Unresolved location hold';
    END;
END $$;
ROLLBACK;
