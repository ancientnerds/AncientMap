-- 0034_source_meta_mycenaean_atlas_licence.sql
--
-- The Mycenaean Atlas is CC BY-SA 4.0 (http://www.helladic.info/info.html, checked 2026-12-29), as
-- the disclaimer already states. source_meta still said CC BY 4.0, and
-- `UnifiedLoader._init_source_meta` never updates the licence of an existing row, so the
-- static exporter and the public API kept publishing the wrong licence.
--
-- Forward-only and idempotent: re-running the file changes nothing.

UPDATE source_meta
SET license = 'CC BY-SA 4.0'
WHERE id = 'mycenaean_atlas';
