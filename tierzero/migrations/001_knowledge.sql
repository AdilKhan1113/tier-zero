CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE kb_articles (
    id            text PRIMARY KEY,
    title         text NOT NULL,
    category      text NOT NULL,
    systems       text[] NOT NULL DEFAULT '{}',
    last_reviewed date NOT NULL,
    owner_team    text NOT NULL,
    audience      text NOT NULL CHECK (audience IN ('employee', 'technician')),
    body          text NOT NULL,
    content_hash  text NOT NULL,
    source        text NOT NULL DEFAULT 'seed' CHECK (source IN ('seed', 'learned')),
    updated_at    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE kb_chunks (
    id            text PRIMARY KEY,              -- KB-032#3
    article_id    text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
    section       int  NOT NULL,                 -- the 3 in [KB-032 §3]
    heading_path  text[] NOT NULL DEFAULT '{}',
    text          text NOT NULL,
    content_hash  text NOT NULL,                 -- text + metadata + embedding model
    embedding     vector(384) NOT NULL,
    tsv           tsvector NOT NULL,
    length        int NOT NULL,                  -- lexeme count, for BM25
    UNIQUE (article_id, section)
);
CREATE INDEX kb_chunks_tsv ON kb_chunks USING gin (tsv);

-- Term frequencies, unpacked from the tsvector, so BM25 is one join.
CREATE TABLE kb_terms (
    term     text NOT NULL,
    chunk_id text NOT NULL REFERENCES kb_chunks(id) ON DELETE CASCADE,
    tf       int  NOT NULL,
    PRIMARY KEY (term, chunk_id)
);

-- Which articles cover the same ground. Used to spot conflicts between old and new guidance.
CREATE TABLE kb_related (
    article_id text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
    other_id   text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
    similarity real NOT NULL,
    PRIMARY KEY (article_id, other_id)
);

CREATE TABLE history_tickets (
    id           text PRIMARY KEY,
    opened_at    timestamptz NOT NULL,
    requester_id text NOT NULL,
    category     text NOT NULL,
    subject      text NOT NULL,
    body         text NOT NULL,
    resolution   text NOT NULL,
    article_ids  text[] NOT NULL DEFAULT '{}',
    outcome      text NOT NULL CHECK (outcome IN ('confirmed', 'reopened')),
    resolved_by  text NOT NULL,
    content_hash text NOT NULL,
    embedding    vector(384) NOT NULL
);
