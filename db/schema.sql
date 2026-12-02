-- Steam Game Intelligence Agent - relational schema (Phase 2).
--
-- Table and column names follow the Phase 2 relational model exactly.
-- NOTE: column types and ON DELETE rules here are a reconstruction from the
-- Phase 2 report. If the team's original CREATE TABLE script differs, keep
-- the original: the application only depends on the table and column names.

CREATE TABLE game (
    app_id               INTEGER PRIMARY KEY,
    name                 TEXT    NOT NULL,
    release_date         DATE,
    estimated_owners_min INTEGER,
    estimated_owners_max INTEGER,
    peak_ccu             INTEGER,
    required_age         INTEGER,
    price                NUMERIC(10, 2),
    discount             INTEGER,
    dlc_count            INTEGER,
    windows              BOOLEAN,
    mac                  BOOLEAN,
    linux                BOOLEAN,
    metacritic_score     INTEGER,
    positive_reviews     INTEGER,
    negative_reviews     INTEGER,
    achievements         INTEGER,
    recommendations      INTEGER,
    average_playtime     INTEGER,
    median_playtime      INTEGER
);

CREATE TABLE developer (
    developer_id INTEGER PRIMARY KEY,
    name         TEXT NOT NULL
);

CREATE TABLE publisher (
    publisher_id INTEGER PRIMARY KEY,
    name         TEXT NOT NULL
);

CREATE TABLE genre    (name TEXT PRIMARY KEY);
CREATE TABLE tag      (name TEXT PRIMARY KEY);
CREATE TABLE category (name TEXT PRIMARY KEY);
CREATE TABLE language (name TEXT PRIMARY KEY);

CREATE TABLE develops (
    app_id       INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    developer_id INTEGER REFERENCES developer (developer_id),
    PRIMARY KEY (app_id, developer_id)
);

CREATE TABLE publishes (
    app_id       INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    publisher_id INTEGER REFERENCES publisher (publisher_id),
    PRIMARY KEY (app_id, publisher_id)
);

CREATE TABLE has_genre (
    app_id     INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    genre_name TEXT    REFERENCES genre (name),
    PRIMARY KEY (app_id, genre_name)
);

CREATE TABLE has_tag (
    app_id   INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    tag_name TEXT    REFERENCES tag (name),
    PRIMARY KEY (app_id, tag_name)
);

CREATE TABLE has_category (
    app_id        INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    category_name TEXT    REFERENCES category (name),
    PRIMARY KEY (app_id, category_name)
);

CREATE TABLE supports (
    app_id        INTEGER REFERENCES game (app_id) ON DELETE CASCADE,
    language_name TEXT    REFERENCES language (name),
    full_audio    BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY (app_id, language_name)
);
