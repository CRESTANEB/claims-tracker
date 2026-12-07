CREATE TABLE IF NOT EXISTS claims (
    id            SERIAL PRIMARY KEY,
    facility      VARCHAR(120)   NOT NULL,
    insurer       VARCHAR(80)    NOT NULL,
    member_number VARCHAR(30)    NOT NULL,
    amount_kes    NUMERIC(12, 2) NOT NULL CHECK (amount_kes > 0),
    status        VARCHAR(10)    NOT NULL DEFAULT 'submitted'
                  CHECK (status IN ('submitted', 'approved', 'rejected', 'paid')),
    created_at    TIMESTAMPTZ    NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ    NOT NULL DEFAULT now()
);

-- The claims list is filtered by status, so the filter column gets an index.
CREATE INDEX IF NOT EXISTS claims_status_idx ON claims (status);

-- Who recorded the claim, and who last moved it. Plain usernames rather than
-- a foreign key: this is an audit trail, and it must still read correctly
-- after an account is removed.
ALTER TABLE claims ADD COLUMN IF NOT EXISTS created_by VARCHAR(40);
ALTER TABLE claims ADD COLUMN IF NOT EXISTS updated_by VARCHAR(40);

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    username      VARCHAR(40)  NOT NULL UNIQUE,
    -- A scrypt hash from Werkzeug. Never a password.
    password_hash TEXT         NOT NULL,
    role          VARCHAR(10)  NOT NULL CHECK (role IN ('clerk', 'manager')),
    -- Counted in the database, not in process memory: Gunicorn runs several
    -- workers, and a per-worker counter would multiply the allowed attempts.
    failed_logins INTEGER      NOT NULL DEFAULT 0,
    locked_until  TIMESTAMPTZ,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT now()
);
