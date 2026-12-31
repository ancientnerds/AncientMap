-- 0037_film_knowledge.sql
--
-- The checked facts behind our films (owner decision, 31 December 2026): once he has approved a
-- film's text, the film studio sends its facts, and Lyra and Theo use them with their original
-- source. The design is docs/superpowers/specs/2026-12-31-film-knowledge-design.md.
--
-- film_knowledge           one row per film: whose text was approved when, for which site
-- film_facts               one statement per row of the film's ledger, beside its evidence
-- film_page_notes          where a site page does not fit a fact: a proposal for the owner
-- film_knowledge_receipts  every delivery that changed something, with what was refused and why
--
-- WHY NOT knowledge_claims: its rows are public and curated by hand, and the curator overwrites
-- them. A film's facts have another life: they come and go with the film's own ledger.
--
-- Nothing is ever deleted here by the application: a fact that no longer holds is withdrawn with
-- its reason. A site that goes takes no fact with it (SET NULL), because the source still says it.
--
-- Forward-only and idempotent. The models are pipeline.database.FilmKnowledge, FilmFact,
-- FilmPageNote and FilmKnowledgeReceipt.

CREATE TABLE IF NOT EXISTS film_knowledge (
    film              varchar(80)  PRIMARY KEY,
    studio_film       varchar(120),
    title             varchar(300) NOT NULL,
    format            varchar(40)  NOT NULL,
    language          varchar(20)  NOT NULL,
    site_id           uuid         REFERENCES unified_sites(id) ON DELETE SET NULL,
    script_sha256     varchar(64)  NOT NULL,
    content_sha256    varchar(64)  NOT NULL,
    text_approved_on  date         NOT NULL,
    approval_words    text         NOT NULL,
    youtube_id        varchar(11),
    public_at         timestamptz,
    withdrawn_reason  text,
    received_at       timestamptz  NOT NULL,
    changed_at        timestamptz  NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_film_knowledge_site ON film_knowledge (site_id);

CREATE TABLE IF NOT EXISTS film_facts (
    film             varchar(80) NOT NULL REFERENCES film_knowledge(film) ON DELETE CASCADE,
    fact_id          text        NOT NULL,
    statement        text        NOT NULL,
    contested        boolean     NOT NULL,
    proof            varchar(20) NOT NULL CHECK (proof IN ('quote_found', 'read_on_scan')),
    claim            text        NOT NULL,
    quotes           jsonb       NOT NULL,
    source           text        NOT NULL,
    urls             jsonb       NOT NULL,
    as_of            text        NOT NULL,
    spoken_in        jsonb       NOT NULL,
    withdrawn_reason text,
    received_at      timestamptz NOT NULL,
    changed_at       timestamptz NOT NULL,
    PRIMARY KEY (film, fact_id)
);

CREATE TABLE IF NOT EXISTS film_page_notes (
    id             serial      PRIMARY KEY,
    film           varchar(80) NOT NULL REFERENCES film_knowledge(film) ON DELETE CASCADE,
    note_key       varchar(64) NOT NULL,
    kind           varchar(20) NOT NULL CHECK (kind IN ('contradicts', 'missing')),
    field          varchar(20) NOT NULL,
    page_says      text        NOT NULL,
    fact_ids       jsonb       NOT NULL,
    note           text        NOT NULL,
    proposal       text        NOT NULL,
    state          varchar(20) NOT NULL
                   CHECK (state IN ('open', 'accepted', 'declined', 'written', 'gone')),
    decision_words text,
    created_at     timestamptz NOT NULL,
    decided_at     timestamptz,
    UNIQUE (film, note_key)
);

CREATE TABLE IF NOT EXISTS film_knowledge_receipts (
    id             serial      PRIMARY KEY,
    film           varchar(80) NOT NULL REFERENCES film_knowledge(film) ON DELETE CASCADE,
    received_at    timestamptz NOT NULL,
    content_sha256 varchar(64) NOT NULL,
    counts         jsonb       NOT NULL,
    refused        jsonb       NOT NULL,
    refused_notes  jsonb       NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_film_knowledge_receipts_film
    ON film_knowledge_receipts (film, id DESC);
