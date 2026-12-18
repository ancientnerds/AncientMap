-- Disposable PostgreSQL test DB ONLY. Run before migrations/0032_radar_publication.sql.
CREATE TABLE unified_sites (id uuid primary key, name text, lat float, lon float,
    source_id text, scope_status text, site_type text,period_start int,period_end int,
    period_name text,country text,description text,thumbnail_url text,source_url text);
CREATE TABLE unified_site_names (site_id uuid,name text,name_type text);
CREATE TABLE source_version_pins (source_id text,snapshot_date date);
CREATE TABLE user_contributions (id uuid primary key, source text, name text, corrected_name text,
    enrichment_status text, promoted_site_id uuid, enrichment_data jsonb,
    source_url text, mention_count int, country text, site_type text, period_name text,
    period_start int,period_end int,thumbnail_url text,wikipedia_url text, created_at timestamp default now(),
    lat float,lon float,description text,wikidata_id text);
CREATE TABLE site_proposals (id uuid primary key, status text,promoted_site_id uuid, contribution_id uuid,
    aliases text[],name text,country text,lat float,lon float,wikidata_qid text,place_class text,
    evidence_count int,first_seen_at timestamp,description text,site_type text,resolved_label text);
CREATE TABLE news_channels (id int primary key,name text);
CREATE TABLE news_videos (id text primary key,channel_id int,published_at timestamp);
CREATE TABLE news_items (id int primary key,site_id uuid,site_name_extracted text,video_id text,
    timestamp_seconds integer, speculative_tag text, news_category text,facts jsonb,created_at timestamp default now(),
    significance int, screenshot_url text);
INSERT INTO news_channels VALUES (1,'Channel');
INSERT INTO news_videos VALUES ('video',1,now()),('next',1,now());
INSERT INTO unified_sites(id,name,lat,lon,source_id) VALUES
 ('00000000-0000-0000-0000-000000000001','Original',40,20,'ancient_nerds'),
 ('00000000-0000-0000-0000-000000000002','New',41,20,'lyra'),
 ('00000000-0000-0000-0000-000000000003','Historical',42,20,'lyra');
INSERT INTO user_contributions (id,source,name,enrichment_status,lat,lon,enrichment_data,country) VALUES
 ('10000000-0000-0000-0000-000000000001','lyra','New','enriched',41,20,'{"news_item_ids":[10]}','Albania'),
 ('10000000-0000-0000-0000-000000000002','lyra','New','enriched',36,35,NULL,'Turkey'),
 ('10000000-0000-0000-0000-000000000003','lyra','Rejected','dismissed',40,20,NULL,NULL),
 ('10000000-0000-0000-0000-000000000004','user','Private','enriched',40,20,NULL,NULL);
ALTER TABLE news_videos ADD COLUMN status text, ADD COLUMN transcript_text text, ADD COLUMN duration_minutes float;
ALTER TABLE news_channels ADD COLUMN enabled boolean DEFAULT true;
ALTER TABLE user_contributions ADD COLUMN status text DEFAULT 'pending';
ALTER TABLE site_proposals ADD COLUMN merged_into_site_id uuid, ADD COLUMN external_site_id uuid;
CREATE TABLE site_proposal_evidence (
    id bigserial PRIMARY KEY, proposal_id uuid, source_table text, source_pk text
);
ALTER TABLE news_items ADD COLUMN post_text text;
