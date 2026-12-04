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
