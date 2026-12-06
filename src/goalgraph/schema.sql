-- Goal Graph schema（意味論の正本は docs/contract.md）。
-- schema 管理ロールで `gg schema apply` から適用する。何度適用しても同じ結果になる。

CREATE TABLE IF NOT EXISTS goals (
    project_id          text        NOT NULL CHECK (project_id ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
    id                  text        NOT NULL CHECK (id ~ '^GOAL-[0-9]{3,}$'),
    kind                text        NOT NULL CHECK (kind IN ('root', 'mini')),
    title               text        NOT NULL CHECK (length(title) > 0),
    description         text        NOT NULL DEFAULT '',
    acceptance_criteria text        NOT NULL DEFAULT '',
    status              text        NOT NULL DEFAULT 'open'
                                    CHECK (status IN ('open', 'verified', 'cancelled')),
    priority            text        NOT NULL DEFAULT 'P2' CHECK (priority IN ('P0', 'P1', 'P2', 'P3')),
    version             integer     NOT NULL DEFAULT 1 CHECK (version >= 1),
    created_at          timestamptz NOT NULL DEFAULT now(),
    updated_at          timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, id),
    CHECK (kind = 'mini' OR status <> 'cancelled')
);

CREATE UNIQUE INDEX IF NOT EXISTS goals_one_root_per_project ON goals (project_id) WHERE kind = 'root';

CREATE TABLE IF NOT EXISTS goal_edges (
    project_id text NOT NULL,
    source_id  text NOT NULL,
    target_id  text NOT NULL,
    relation   text NOT NULL CHECK (relation IN ('requires', 'blocked_by')),
    PRIMARY KEY (project_id, source_id, target_id, relation),
    FOREIGN KEY (project_id, source_id) REFERENCES goals (project_id, id),
    FOREIGN KEY (project_id, target_id) REFERENCES goals (project_id, id),
    CHECK (source_id <> target_id)
);

CREATE INDEX IF NOT EXISTS goal_edges_target ON goal_edges (project_id, target_id);

CREATE TABLE IF NOT EXISTS goal_issues (
    project_id   text    NOT NULL,
    goal_id      text    NOT NULL,
    repository   text    NOT NULL,
    issue_number integer NOT NULL CHECK (issue_number > 0),
    relation     text    NOT NULL CHECK (relation IN ('required', 'candidate', 'deferred')),
    PRIMARY KEY (project_id, goal_id, repository, issue_number),
    FOREIGN KEY (project_id, goal_id) REFERENCES goals (project_id, id)
);

CREATE TABLE IF NOT EXISTS events (
    id         bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id text        NOT NULL CHECK (project_id ~ '^[a-z0-9][a-z0-9._-]{0,63}$'),
    goal_id    text,
    actor      text        NOT NULL CHECK (length(actor) > 0),
    event_type text        NOT NULL CHECK (event_type IN (
                               'created', 'updated', 'relationship_changed', 'issue_linked',
                               'fact', 'hint', 'decision', 'result', 'verified', 'invalidated')),
    payload    jsonb       NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(payload) = 'object'),
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (project_id, goal_id) REFERENCES goals (project_id, id)
);

CREATE INDEX IF NOT EXISTS events_project_goal ON events (project_id, goal_id, id);

-- Timeline は追記のみ。
CREATE OR REPLACE FUNCTION events_append_only() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'events is append-only';
END;
$$;

DROP TRIGGER IF EXISTS events_append_only ON events;
CREATE TRIGGER events_append_only
    BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION events_append_only();

-- 通常利用ロール（deploy/production/initdb/01-roles.sh が作る）への権限。ロールが無い環境では何もしない。
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'gg_app') THEN
        GRANT SELECT, INSERT, UPDATE ON goals TO gg_app;
        GRANT SELECT, INSERT, DELETE ON goal_edges TO gg_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON goal_issues TO gg_app;
        GRANT SELECT, INSERT ON events TO gg_app;
    END IF;
END;
$$;
