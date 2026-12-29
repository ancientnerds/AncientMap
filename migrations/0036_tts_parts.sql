-- 0036_tts_parts.sql
--
-- tts_parts: the finished paragraphs of a paper narration that is not complete yet.
--
-- WHY: a paper has 35,000 to 46,000 characters, and the MiniMax plan that pays for speech is
-- shared with news and research, so its window can close before a paper is complete. Such a
-- request waited as no_quota forever. The owner decided on 2026-12-29 to narrate it over several
-- days and to publish the audio only when it is complete.
--
-- WHY HERE and not in a file: every deploy that touches pipeline/ recreates the Lyra container,
-- and the finished paragraphs must survive that. This database's volume does.
--
-- One row per narrated paragraph. text_sha256 names the version (model, voice and text) the
-- paragraph belongs to, so a changed paper never mixes two versions. The rows go when the audio
-- is published, when the text changes and when the paper is deleted. They take about 1 KB per
-- narrated character while a paper is under way (MP3, 128 kbit/s).
--
-- Forward-only and idempotent. The model is pipeline.database.TtsPart.

CREATE TABLE IF NOT EXISTS tts_parts (
    paper_id    uuid        NOT NULL REFERENCES research_requests(id) ON DELETE CASCADE,
    text_sha256 varchar(64) NOT NULL,
    position    integer     NOT NULL,
    audio       bytea       NOT NULL,
    PRIMARY KEY (paper_id, text_sha256, position)
);
