-- Operators only. Each month is UTC. Video counts use publication date,
-- pending cases use creation date, public figures use real release timestamps.
-- A NULL month means an unavailable date, never a synthetic discovery date.
WITH videos AS (
    SELECT v.channel_id, date_trunc('month', v.published_at)::date AS month,
           count(DISTINCT v.id) AS videos,
           count(DISTINCT v.id) FILTER (WHERE v.status = 'skipped') AS skipped,
           count(DISTINCT v.id) FILTER (WHERE v.status = 'failed') AS failed,
           count(DISTINCT v.id) FILTER (WHERE NULLIF(v.transcript_text,'') IS NULL
                                        AND v.status <> 'skipped') AS missing_transcripts,
           count(DISTINCT v.id) FILTER (WHERE v.duration_minutes > 0
                                         AND v.duration_minutes < :minimum) AS below_duration,
           count(i.id) FILTER (WHERE i.site_name_extracted IS NOT NULL) AS extracted_mentions,
           count(i.id) FILTER (WHERE i.site_name_extracted IS NOT NULL
                                 AND i.timestamp_seconds BETWEEN 0 AND :trim - 1) AS known_early_mentions,
           count(i.id) FILTER (WHERE i.site_name_extracted IS NOT NULL
                                 AND i.timestamp_seconds IS NULL) AS untimed_mentions
    FROM news_videos v LEFT JOIN news_items i ON i.video_id = v.id
    GROUP BY 1,2
), cases AS (
    SELECT DISTINCT v.channel_id, c.id, c.created_at, h.contribution_id IS NOT NULL AS on_hold
    FROM user_contributions c
    CROSS JOIN LATERAL jsonb_array_elements_text(
        CASE WHEN jsonb_typeof(c.enrichment_data->'news_item_ids') = 'array'
             THEN c.enrichment_data->'news_item_ids' ELSE '[]'::jsonb END
    ) AS anchor(value)
    JOIN news_items i ON i.id::text = anchor.value
    JOIN news_videos v ON v.id = i.video_id
    LEFT JOIN radar_location_holds h ON h.contribution_id = c.id AND h.resolved_at IS NULL
    WHERE c.source = 'lyra' AND c.status = 'pending' AND c.promoted_site_id IS NULL
      AND c.enrichment_status IN ('pending','enriching','enriched','failed')
), backlog AS (
    SELECT channel_id, date_trunc('month', created_at)::date AS month,
           count(*) AS pending, min(created_at) AS oldest_pending,
           count(*) FILTER (WHERE on_hold) AS location_holds
    FROM cases GROUP BY 1,2
), citations AS (
    -- The same video may have several timestamped citations to one place.
    SELECT DISTINCT e.channel_id, e.site_id, e.video_id, e.first_seen,
           e.published_at AS uploaded, s.published_at AS released,
           greatest(e.first_seen, s.published_at) AS visible_since
    FROM radar_visible_evidence e JOIN radar_visible_sites s ON s.id = e.site_id
), discoveries AS (
    -- Credit a discovered site once to its first visible citation. Adding a
    -- later source to an old site never earns another discovery.
    SELECT DISTINCT ON (site_id) channel_id, site_id, video_id, released, uploaded
    FROM citations
    WHERE released IS NOT NULL AND first_seen <= released
    ORDER BY site_id, first_seen, video_id
), published AS (
    SELECT channel_id, date_trunc('month', released AT TIME ZONE 'UTC')::date AS month,
           count(*) AS released_sites, array_agg(site_id ORDER BY site_id) AS released_site_ids,
           percentile_cont(0.5) WITHIN GROUP (
               ORDER BY extract(epoch FROM (released AT TIME ZONE 'UTC') - uploaded)
           ) FILTER (WHERE uploaded IS NOT NULL) AS median_upload_to_release_seconds
    FROM discoveries GROUP BY 1,2
), evidence AS (
    SELECT e.channel_id, date_trunc('month', visible_since AT TIME ZONE 'UTC')::date AS month,
           count(*) AS site_video_pairs,
           count(DISTINCT e.site_id) FILTER (WHERE d.site_id IS NULL) AS sites_with_additional_evidence
    FROM citations e LEFT JOIN discoveries d USING (site_id, video_id)
    GROUP BY 1,2
), months AS (
    SELECT channel_id, month FROM videos UNION SELECT channel_id, month FROM backlog
    UNION SELECT channel_id, month FROM published UNION SELECT channel_id, month FROM evidence
)
SELECT c.id AS channel_id, c.name, m.month, c.enabled, c.radar_fetch_status,
       c.radar_last_attempt_at, c.radar_last_success_at,
       coalesce(v.videos,0) AS videos, coalesce(v.skipped,0) AS skipped,
       coalesce(v.failed,0) AS failed, coalesce(v.missing_transcripts,0) AS missing_transcripts,
       coalesce(v.below_duration,0) AS below_duration,
       coalesce(v.extracted_mentions,0) AS extracted_mentions,
       coalesce(v.known_early_mentions,0) AS known_early_mentions,
       coalesce(v.untimed_mentions,0) AS untimed_mentions,
       coalesce(b.pending,0) AS pending, b.oldest_pending, coalesce(b.location_holds,0) AS location_holds,
       coalesce(p.released_sites,0) AS released_sites, p.released_site_ids,
       p.median_upload_to_release_seconds,
       coalesce(e.site_video_pairs,0) AS site_video_pairs,
       coalesce(e.sites_with_additional_evidence,0) AS sites_with_additional_evidence
FROM news_channels c LEFT JOIN months m ON m.channel_id = c.id
LEFT JOIN videos v ON v.channel_id = c.id AND v.month IS NOT DISTINCT FROM m.month
LEFT JOIN backlog b ON b.channel_id = c.id AND b.month IS NOT DISTINCT FROM m.month
LEFT JOIN published p ON p.channel_id = c.id AND p.month IS NOT DISTINCT FROM m.month
LEFT JOIN evidence e ON e.channel_id = c.id AND e.month IS NOT DISTINCT FROM m.month
ORDER BY c.id, m.month DESC NULLS LAST
