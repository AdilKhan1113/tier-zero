INSERT INTO automations (name, description, every) VALUES
    ('learning', 'Drafts an article when a person solves something we have no article for', NULL),
    ('staleness', 'Flags articles that keep failing', '10 minutes');

-- A draft is written by the agent and stays out of the knowledge base until a person approves it.
CREATE TABLE kb_drafts (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ticket_id    bigint NOT NULL UNIQUE REFERENCES tickets(id) ON DELETE CASCADE,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'discarded')),
    draft        jsonb NOT NULL,                  -- what the agent wrote
    final        jsonb,                           -- what the reviewer approved
    warnings     text[] NOT NULL DEFAULT '{}',    -- things the reviewer should look at
    closest_id   text REFERENCES kb_articles(id) ON DELETE SET NULL,
    closest_similarity real,
    model        text NOT NULL,
    article_id   text UNIQUE,
    decided_by   text REFERENCES directory(employee_id),
    decided_at   timestamptz,
    comment      text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT decision_needs_a_person CHECK (
        status = 'pending' OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)),
    CONSTRAINT approval_names_the_article CHECK (
        (status = 'approved') = (article_id IS NOT NULL AND final IS NOT NULL))
);

-- "Never published without approval" holds in the database too, whatever the code does.
CREATE FUNCTION guard_learned_articles() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.source = 'learned' AND NOT EXISTS (
        SELECT 1 FROM kb_drafts d JOIN directory p ON p.employee_id = d.decided_by
        WHERE d.article_id = NEW.id AND d.status = 'approved' AND p.role IN ('technician', 'it_lead')
    ) THEN
        RAISE EXCEPTION 'article % has no approved draft', NEW.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER kb_articles_guard BEFORE INSERT OR UPDATE ON kb_articles
    FOR EACH ROW EXECUTE FUNCTION guard_learned_articles();

ALTER TABLE kb_articles ADD COLUMN retired_at timestamptz;   -- kept for the record, no longer searched

-- One row per article and ticket: did the answer hold?
CREATE TABLE article_outcomes (
    article_id text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
    ticket     text NOT NULL,                     -- H-0123 or TZ-1042
    helped     boolean NOT NULL,
    at         timestamptz NOT NULL,
    PRIMARY KEY (article_id, ticket)
);

-- A person looked at the article. Outcomes from before that no longer count.
CREATE TABLE article_reviews (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    article_id  text NOT NULL REFERENCES kb_articles(id) ON DELETE CASCADE,
    reviewed_by text NOT NULL REFERENCES directory(employee_id),
    result      text NOT NULL CHECK (result IN ('still correct', 'retired')),
    comment     text NOT NULL,
    at          timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE article_health (
    article_id    text PRIMARY KEY REFERENCES kb_articles(id) ON DELETE CASCADE,
    helped        int NOT NULL,
    failed        int NOT NULL,
    mean          real NOT NULL,                  -- posterior mean of the failure rate
    low           real NOT NULL,                  -- 95% credible interval
    high          real NOT NULL,
    p_bad         real NOT NULL,                  -- P(failure rate > threshold)
    flagged       boolean NOT NULL,
    flagged_since timestamptz,
    updated_at    timestamptz NOT NULL DEFAULT now()
);
