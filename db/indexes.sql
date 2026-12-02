-- Optional: indexes that speed up the application's most common lookups.
-- Safe to run on the Phase 2 database:  psql steamdb -f db/indexes.sql
-- The primary keys already index (app_id, ...); these cover the other side.

CREATE INDEX IF NOT EXISTS idx_has_genre_name     ON has_genre (genre_name);
CREATE INDEX IF NOT EXISTS idx_has_tag_name       ON has_tag (tag_name);
CREATE INDEX IF NOT EXISTS idx_has_category_name  ON has_category (category_name);
CREATE INDEX IF NOT EXISTS idx_supports_language  ON supports (language_name);
CREATE INDEX IF NOT EXISTS idx_develops_developer ON develops (developer_id);
CREATE INDEX IF NOT EXISTS idx_publishes_publisher ON publishes (publisher_id);
CREATE INDEX IF NOT EXISTS idx_game_release_date  ON game (release_date);

ANALYZE;
