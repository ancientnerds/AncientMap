-- Fail closed for historical imports. No historical verified_at is proof of approval.
BEGIN;
ALTER TABLE news_channels ADD COLUMN IF NOT EXISTS radar_last_success_at timestamptz,
    ADD COLUMN IF NOT EXISTS radar_last_attempt_at timestamptz,
    ADD COLUMN IF NOT EXISTS radar_fetch_status text;
ALTER TABLE news_items ADD COLUMN IF NOT EXISTS radar_verified boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS radar_location_holds (
    contribution_id uuid PRIMARY KEY, resolved_at timestamptz, resolved_by text, review_version text
);
INSERT INTO radar_location_holds(contribution_id) VALUES
('0703cb85-9d56-4978-b8a6-9f83ba58899e'),
('073f769d-9b18-4053-ba53-f7466e28ff19'),
('07a85dc2-dcef-4add-b6b7-db8b55746e5c'),
('0dd560eb-ffb6-4d7c-99bf-8b03bdebce3e'),
('0fdc5c16-13ae-47fb-b2cc-d1808ac47d26'),
('114a02df-8c62-4854-8deb-01d88589e926'),
('15248bec-b432-41c7-8a48-856b0b7fa381'),
('152d2fc4-f0cd-40b8-be8b-997dd71b3d81'),
('164058c6-5df3-4287-9380-ea787b8e5699'),
('1ab13c8d-ca70-4e63-98a0-c16050f33786'),
('1f08c23d-9e6b-415a-96d5-7e31b7c2c5db'),
('2094a83d-5930-41fe-a786-368a5aa7f013'),
('232934f7-8e61-4937-bac1-4420fbd834df'),
('25ed6ba8-5b21-4e67-bd2e-4b779c5b7751'),
('2615331d-5248-4b96-abdf-8ccc24f97a0f'),
('28541275-49ab-4689-9791-efd10c18fadc'),
('2a26f221-b0d3-4e4e-b4ad-83c677125c84'),
('2f3a4f83-cda2-4737-a359-9c328ef7f75e'),
('33320c42-2398-4587-9442-875e428f8db8'),
('36b1b6ba-1105-4470-a38b-71a009e68a2e'),
('393f59f9-13dc-4b74-b9a1-4b05dcff33fc'),
('399dac89-18c9-4ecb-9c28-861b0b21aa6e'),
('3aaf3f00-8b84-4b84-8bf9-ad11042b841f'),
('3acf1ad9-1120-4e06-85cf-d8ffc02f2be1'),
('448e5bea-6b31-4d38-991b-80e336bf5e6f'),
('4ec8f5b2-f460-470a-9d5d-3e21d6821c25'),
('536b3568-9160-487b-baf8-e8bcdb074692'),
('53deb5b8-b67f-4503-a7f2-13d67442ead5'),
('576bfbf4-c0ef-4256-8a28-cfc43af6658a'),
('659665e9-de67-4f69-8ee6-a2f892fcec9b'),
('665f7ee3-42d0-435b-a3ad-a49ef1e59d66'),
('6bbaaffa-a92f-41d0-b7fc-65139fede49f'),
('703991ba-12f9-41a3-8326-b23878215ab7'),
('70b66f60-24ae-405a-a177-64c9cef95316'),
('7773bd03-9c29-453d-a3c0-744fcd5f3588'),
('7869f2ea-f22b-4de7-9cf6-3b0a602df864'),
('7d180a26-454f-452c-a4ce-e72eeb12fdd6'),
('7e825521-4778-42d8-9d3d-a67e3b30416c'),
('7f24c4fa-8018-4d61-87a6-84ad0cd35578'),
('7fbba15d-49c7-435c-9784-b565d87d313d'),
('8341cde5-19f7-47e3-a7a2-f211cb064cc3'),
('84957ce3-7980-4771-b99b-19b15826a0d8'),
('85ec5c27-7847-46c4-afc8-ad152dd3f388'),
('88370708-c296-4e22-bc14-613b481c2158'),
('8a258435-7d5b-4aaa-bceb-fade906ff6bc'),
('8a8445b3-5793-4294-887c-59cadf62091c'),
('8b6e987f-61aa-4315-b5d4-5098c6b2365c'),
('8b7ffedf-8bfa-4fc3-a61d-075524f2fb43'),
('8c62e5d1-c834-41f3-bb4c-bc6c6171b06e'),
('8dd3d686-994a-4e0f-a4f9-79f78491b383'),
('911cb292-c25e-43a6-badd-9a5fff98f37c'),
('95b54875-0fac-4205-ac95-8aef63a016ae'),
('99e85ee4-43ac-4bd8-a9af-6866108dc352'),
('9bb3e45c-1ac7-4296-996e-c4481d332607'),
('9d22734a-ee40-4b99-ab6b-7292e148aa75'),
('a06b123d-0b49-481f-850c-3d4ade69b72d'),
('a17cd5b7-7d38-4aa2-bd90-de0733bb5348'),
('a249319b-68d4-42f2-a08e-ab6e09c18567'),
('a27b8239-8904-45e9-9df9-1cbf62053b88'),
('a3423f1d-1059-448c-8856-1415ce94aa55'),
('a9f4f877-681b-4566-a5b2-fbda0ef3bae2'),
('abfcaa55-6dd6-42ba-b088-0ebe6bd41644'),
('ac4c0b24-8d12-4d97-bd93-e0414046963b'),
('b0734d04-4d62-424a-86f6-e73768f64817'),
('b4b1bb9a-eac2-43f3-bc60-c4b0f3a2d627'),
('b52b9db9-19c5-4979-904f-a1c7858deb99'),
('b8403388-4786-4c0c-9fa2-e7d0b1adf1a7'),
('bc0d0654-6544-42d9-8aed-bf08dbd334ef'),
('bc701410-0568-48c7-9360-49812523a4ef'),
('bdf57318-b513-4a31-802a-bbc81ec61174'),
('c0d7710a-f297-471e-a587-f3f7ea415705'),
('c4ed5e33-2a55-4aa7-b1d9-b85fd480ed71'),
('c8833ac7-716e-4f5b-9b58-e151bbd58657'),
('ceff6888-429a-4c1e-8902-8fe9b33c002e'),
('d68dbd33-96ee-4436-979d-53f1195466d0'),
('d8598ab8-b51b-45e4-97ef-5609f7feff94'),
('d90131bd-08b9-4545-b58c-eb5937c5be22'),
('da9a1444-f409-4152-8529-2303bf2be997'),
('dacf2d36-5503-40fd-acf5-4485a0d86c5e'),
('dae57932-52a5-4064-b4ab-b945894074a6'),
('dd134d4f-bb78-4c19-89a2-561eb1b6e864'),
('df3eeedf-b64a-432d-a949-5e67f9d91a24'),
('df42b6f2-fece-44cd-9d0c-7612e5a69951'),
('e51d8032-b7ab-444d-b1ee-7d73cf5fd3de'),
('e52af95b-f159-4f31-b40a-8fa21cbecca5'),
('e90ea770-36d9-49f0-94c5-76222c82fdb8'),
('ec180fed-e061-437e-bfd1-35e4a4c39c14'),
('ed954fa1-7ed4-4e88-a18a-56f4b96e1b80'),
('f2b8ecaa-3e7e-47f3-8ccb-de33434361f2'),
('f32e7505-30dc-4911-8a72-fa29a3befa88'),
('f4c5fe57-177b-4088-a65c-8c2dc5450bd5'),
('f6ae1351-3af3-454a-9081-4ccc43c56996'),
('f82f0405-9bdc-4e34-8407-70485ec8edb3'),
('fc292e8e-4a8a-4366-9a35-86af2759ec88')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS radar_publications (
    site_id uuid PRIMARY KEY REFERENCES unified_sites(id) ON DELETE CASCADE,
    published_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    withdrawn_at timestamptz
);
CREATE TABLE IF NOT EXISTS radar_evidence_events (
    site_id uuid REFERENCES unified_sites(id) ON DELETE CASCADE,
    video_id text NOT NULL,
    first_seen timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (site_id, video_id)
);
-- One public event per site/video, even when the item is reprocessed under another ID.
-- Each timestamp still has its own citation, read from the live news items.
-- Match pipeline.news_visibility and require a positive transcript verdict.
-- A speculative story can have no subcategory tag.
CREATE OR REPLACE FUNCTION radar_citable(n news_items) RETURNS boolean
LANGUAGE sql IMMUTABLE AS $$
    SELECT n.post_text IS NOT NULL AND n.significance >= 2 AND n.radar_verified
       AND n.timestamp_seconds >= 0 AND n.speculative_tag IS NULL
       AND n.news_category IS DISTINCT FROM 'speculative'
       AND n.news_category IS DISTINCT FROM 'unverified'
$$;
CREATE OR REPLACE FUNCTION radar_track_news() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.site_id IS NOT NULL AND radar_citable(NEW) THEN
        INSERT INTO radar_evidence_events(site_id,video_id,first_seen)
        VALUES (NEW.site_id,NEW.video_id,transaction_timestamp())
        ON CONFLICT DO NOTHING;
    END IF;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS radar_track_news ON news_items;
CREATE TRIGGER radar_track_news AFTER INSERT OR UPDATE ON news_items
    FOR EACH ROW EXECUTE FUNCTION radar_track_news();

-- Only attach a unique item anchor from the reviewed case. A matched external
-- catalogue record may yield to the public site, never another curated point.
CREATE OR REPLACE FUNCTION radar_attach_news(target uuid, cid uuid, pid uuid) RETURNS void
LANGUAGE sql AS $$
    WITH anchors AS (
        SELECT v AS item_id, coalesce(c.enrichment_data->>'matched_site_id',
                                      c.enrichment_data#>>'{db_match,site_id}') AS external_id
        FROM user_contributions c CROSS JOIN LATERAL jsonb_array_elements_text(
            CASE WHEN jsonb_typeof(c.enrichment_data->'news_item_ids')='array'
                 THEN c.enrichment_data->'news_item_ids' ELSE '[]'::jsonb END
        ) AS ids(v) WHERE c.id=cid AND c.source='lyra'
        UNION
        SELECT e.source_pk, p.external_site_id::text
        FROM site_proposal_evidence e JOIN site_proposals p ON p.id=e.proposal_id
        WHERE p.id=pid AND e.source_table='news_items'
    )
    UPDATE news_items n SET site_id=target
    FROM anchors a
    WHERE n.id::text=a.item_id AND n.site_id IS DISTINCT FROM target
      AND EXISTS (SELECT FROM unified_sites s WHERE s.id=target
                  AND s.source_id IN ('ancient_nerds','lyra') AND s.scope_status IS DISTINCT FROM 'retired')
      AND (n.site_id IS NULL OR (n.site_id::text=a.external_id AND EXISTS (
          SELECT FROM unified_sites old WHERE old.id=n.site_id
          AND old.source_id NOT IN ('ancient_nerds','lyra','ancient_nerds_community')
      )))
      AND NOT EXISTS (
          SELECT FROM user_contributions c WHERE c.source='lyra' AND c.id IS DISTINCT FROM cid
          AND c.enrichment_data->'news_item_ids' @> jsonb_build_array(n.id)
      )
      AND NOT EXISTS (
          SELECT FROM site_proposal_evidence e JOIN site_proposals p ON p.id=e.proposal_id
          WHERE e.source_table='news_items' AND e.source_pk=a.item_id AND p.id IS DISTINCT FROM pid
          AND (cid IS NULL OR p.contribution_id IS DISTINCT FROM cid)
      )
$$;

CREATE OR REPLACE FUNCTION radar_publish() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target uuid;
    cid uuid;
    pid uuid;
    is_merge boolean := false;
BEGIN
    IF TG_TABLE_NAME='user_contributions' THEN
        IF NEW.source <> 'lyra' OR NEW.status='rejected' THEN RETURN NEW; END IF;
        cid := NEW.id;
        IF NEW.enrichment_status='matched' AND NEW.enrichment_data#>>'{review,action}'='merge' THEN
            target := (NEW.enrichment_data#>>'{review,site_id}')::uuid;
            is_merge := true;
        ELSIF NEW.enrichment_status='promoted' THEN
            target := NEW.promoted_site_id;
        END IF;
    ELSE
        pid := NEW.id;
        cid := NEW.contribution_id;
        IF NEW.status='merged' THEN
            target := NEW.merged_into_site_id;
            is_merge := true;
        ELSIF NEW.status='approved' THEN
            target := NEW.promoted_site_id;
        END IF;
    END IF;
    IF target IS NULL THEN RETURN NEW; END IF;
    -- A status refresh of a historical import must never opt it in.
    IF NOT is_merge AND TG_OP='UPDATE' AND target IS NOT DISTINCT FROM OLD.promoted_site_id
       THEN RETURN NEW; END IF;
    IF EXISTS (SELECT FROM radar_location_holds WHERE contribution_id=cid AND resolved_at IS NULL)
        THEN RAISE EXCEPTION 'Unresolved location hold'; END IF;
    PERFORM radar_attach_news(target,cid,pid);
    IF is_merge THEN RETURN NEW; END IF;
    -- Linked records may be approved in either order. The initial reference
    -- and publication must share one timestamp in the same transaction.
    INSERT INTO radar_publications(site_id,published_at)
    SELECT id,transaction_timestamp() FROM unified_sites WHERE id=target AND source_id='lyra'
    ON CONFLICT DO NOTHING;
    RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS radar_publish ON user_contributions;
CREATE TRIGGER radar_publish AFTER INSERT OR UPDATE OF promoted_site_id,enrichment_status ON user_contributions
    FOR EACH ROW EXECUTE FUNCTION radar_publish();
DROP TRIGGER IF EXISTS radar_publish ON site_proposals;
CREATE TRIGGER radar_publish AFTER INSERT OR UPDATE OF promoted_site_id,merged_into_site_id ON site_proposals
    FOR EACH ROW EXECUTE FUNCTION radar_publish();

-- Increment once per committing transaction. A bare sequence can expose pre-commit
-- revisions out of order. Defer taking the counter lock until all writers finish.
CREATE TABLE IF NOT EXISTS radar_revision (
    singleton boolean PRIMARY KEY CHECK(singleton), revision bigint NOT NULL, changed_at timestamptz NOT NULL
);
INSERT INTO radar_revision VALUES(true,1,now()) ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS radar_changes (tx bigint PRIMARY KEY);
CREATE OR REPLACE FUNCTION radar_mark_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO radar_changes VALUES (txid_current()) ON CONFLICT DO NOTHING;
    RETURN NULL;
END $$;
CREATE OR REPLACE FUNCTION radar_advance_revision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE radar_revision SET revision=revision+1, changed_at=clock_timestamp();
    DELETE FROM radar_changes WHERE tx=NEW.tx;
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS radar_advance_revision ON radar_changes;
CREATE CONSTRAINT TRIGGER radar_advance_revision AFTER INSERT ON radar_changes
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION radar_advance_revision();
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['unified_sites','user_contributions','site_proposals',
        'news_items','news_videos','radar_publications','radar_location_holds',
        'source_version_pins','unified_site_names'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS radar_mark_change ON %I', t);
        EXECUTE format('CREATE TRIGGER radar_mark_change AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
            ON %I FOR EACH STATEMENT EXECUTE FUNCTION radar_mark_change()', t);
    END LOOP;
END $$;
DROP TRIGGER IF EXISTS radar_mark_change ON news_channels;
CREATE TRIGGER radar_mark_change AFTER UPDATE OF name OR DELETE ON news_channels
    FOR EACH STATEMENT EXECUTE FUNCTION radar_mark_change();
-- Read through the live decision. A withdrawal must win over any earlier event.
CREATE OR REPLACE VIEW radar_visible_sites AS
SELECT s.id,s.name,s.lat,s.lon,s.site_type,s.period_start,s.period_end,s.period_name,
       s.country,s.source_id,s.description,s.thumbnail_url,s.source_url,p.published_at
FROM unified_sites s LEFT JOIN radar_publications p ON p.site_id=s.id
WHERE s.scope_status IS DISTINCT FROM 'retired'
  AND NOT EXISTS (SELECT FROM source_version_pins pin WHERE pin.source_id=s.source_id AND pin.snapshot_date IS NOT NULL)
  AND (s.source_id='ancient_nerds' OR
      (s.source_id='lyra' AND p.published_at IS NOT NULL AND p.withdrawn_at IS NULL
       AND NOT EXISTS (SELECT FROM user_contributions c LEFT JOIN radar_location_holds h
          ON h.contribution_id=c.id AND h.resolved_at IS NULL WHERE c.promoted_site_id=s.id
          AND (c.status='rejected' OR c.enrichment_status IS DISTINCT FROM 'promoted'
               OR h.contribution_id IS NOT NULL))
       AND NOT EXISTS (SELECT FROM site_proposals sp
          LEFT JOIN user_contributions c ON c.id=sp.contribution_id
          LEFT JOIN radar_location_holds h ON h.contribution_id=sp.contribution_id AND h.resolved_at IS NULL
          WHERE (sp.promoted_site_id=s.id OR c.promoted_site_id=s.id)
            AND (sp.status IN ('rejected','out_of_scope','not_a_place')
              OR c.status='rejected' OR c.enrichment_status IN ('dismissed','rejected')
              OR h.contribution_id IS NOT NULL))
       AND (EXISTS (SELECT FROM user_contributions WHERE promoted_site_id=s.id AND source='lyra' AND enrichment_status='promoted')
         OR EXISTS (SELECT FROM site_proposals WHERE promoted_site_id=s.id AND status='approved'))));
CREATE OR REPLACE VIEW radar_visible_evidence AS
SELECT n.id AS news_id,n.site_id,n.video_id,n.timestamp_seconds,n.facts,n.news_category,
       v.published_at,c.name AS channel_name,c.id AS channel_id,e.first_seen
FROM news_items n JOIN radar_evidence_events e USING(site_id,video_id)
JOIN news_videos v ON v.id=n.video_id JOIN news_channels c ON c.id=v.channel_id
JOIN radar_visible_sites s ON s.id=n.site_id
WHERE radar_citable(n);
COMMIT;
