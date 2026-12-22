-- Background work. A job is claimed with FOR UPDATE SKIP LOCKED, so any number of workers can share the queue.
CREATE TABLE jobs (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind        text NOT NULL,
    key         text UNIQUE,                       -- enqueueing the same key twice makes one job
    payload     jsonb NOT NULL DEFAULT '{}',
    status      text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    run_at      timestamptz NOT NULL DEFAULT now(),
    attempts    int NOT NULL DEFAULT 0,
    locked_at   timestamptz,
    error       text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz
);
CREATE INDEX jobs_queued ON jobs (run_at, id) WHERE status = 'queued';

CREATE TABLE automations (
    name        text PRIMARY KEY,
    description text NOT NULL,
    enabled     boolean NOT NULL DEFAULT true,
    every       interval,                          -- NULL: started by an event, not by the clock
    next_run_at timestamptz NOT NULL DEFAULT now(),
    last_run_at timestamptz,
    last_result text
);
INSERT INTO automations (name, description, every) VALUES
    ('email_intake', 'Turns emails to the helpdesk into tickets', '3 seconds'),
    ('agent', 'Lets the agent work on new tickets and replies', NULL),
    ('email_replies', 'Sends replies to employees who wrote by email', NULL),
    ('sla_timers', 'Warns at 75% of a target and marks missed ones', '30 seconds'),
    ('followups', 'Reminds employees who haven''t answered, then closes the ticket', '60 seconds'),
    ('daily_digest', 'Mails the IT lead a summary every working day at 08:00', '60 seconds');

-- Every message seen by the mail automation, in or out. Message-ID makes intake and sending idempotent.
CREATE TABLE email_messages (
    message_id text PRIMARY KEY,
    direction  text NOT NULL CHECK (direction IN ('in', 'out')),
    ticket_id  bigint REFERENCES tickets(id) ON DELETE CASCADE,
    address    text NOT NULL,
    subject    text NOT NULL,
    outcome    text NOT NULL,
    at         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX email_messages_ticket ON email_messages (ticket_id, at);
CREATE TABLE pop3_seen (uid text PRIMARY KEY);

ALTER TABLE tickets
    ADD COLUMN first_response_at timestamptz,
    ADD COLUMN resolution        text,             -- what a technician did, in their own words
    ADD COLUMN resolved_by       text REFERENCES directory(employee_id),
    ADD COLUMN linked_article    text;             -- the article the technician used, if there was one

-- When the SLA clock stood still: we were waiting for the employee, or the ticket was finished until they reopened
-- it. Kept by a trigger, so no code path that changes a status can forget it.
CREATE TABLE ticket_pauses (
    ticket_id  bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    started_at timestamptz NOT NULL,
    ended_at   timestamptz,
    reminded_at timestamptz
);
CREATE INDEX ticket_pauses_ticket ON ticket_pauses (ticket_id);

CREATE FUNCTION track_pauses() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    waiting constant text[] := ARRAY['waiting_employee', 'waiting_identity', 'resolved', 'closed'];
BEGIN
    IF NEW.status = ANY(waiting) AND NOT OLD.status = ANY(waiting) THEN
        INSERT INTO ticket_pauses VALUES (NEW.id, now());
    ELSIF OLD.status = ANY(waiting) AND NOT NEW.status = ANY(waiting) THEN
        UPDATE ticket_pauses SET ended_at = now() WHERE ticket_id = NEW.id AND ended_at IS NULL;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER tickets_pauses AFTER UPDATE OF status ON tickets FOR EACH ROW EXECUTE FUNCTION track_pauses();

CREATE TABLE sla_events (
    ticket_id bigint NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
    target    text NOT NULL CHECK (target IN ('respond', 'resolve')),
    event     text NOT NULL CHECK (event IN ('warning', 'breach')),
    at        timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (ticket_id, target, event)
);

CREATE TABLE digests (
    day     date PRIMARY KEY,
    since   timestamptz NOT NULL,
    until   timestamptz NOT NULL,
    content jsonb NOT NULL,
    sent_at timestamptz NOT NULL DEFAULT now()
);

-- Follow-ups are only the agent's reminders. Waiting for an employee is tracked in ticket_pauses.
ALTER TABLE followups DROP COLUMN kind, ADD UNIQUE (ticket_id, note);

-- A late code can be replaced by a new one, a limited number of times.
ALTER TABLE verification_codes ADD COLUMN sends int NOT NULL DEFAULT 1;
