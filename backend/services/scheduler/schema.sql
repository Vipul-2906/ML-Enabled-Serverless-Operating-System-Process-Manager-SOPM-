CREATE TABLE IF NOT EXISTS jobs (
    id SERIAL PRIMARY KEY,
    function_name VARCHAR(100) NOT NULL,
    payload JSONB,
    status VARCHAR(20) DEFAULT 'pending',
    result TEXT,
    execution_time_ms FLOAT,
    created_at TIMESTAMP DEFAULT (NOW() AT TIME ZONE 'UTC'),
    completed_at TIMESTAMP
);

ALTER TABLE jobs ADD COLUMN IF NOT EXISTS owner TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS workflow_id UUID;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS steps JSONB;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS attempts INT NOT NULL DEFAULT 0;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS claim_id TEXT;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS lease_until TIMESTAMPTZ;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ;
ALTER TABLE jobs ADD COLUMN IF NOT EXISTS available_at TIMESTAMPTZ NOT NULL DEFAULT NOW();

CREATE INDEX IF NOT EXISTS sopm_jobs_owner_recent ON jobs (owner, id DESC);
CREATE INDEX IF NOT EXISTS sopm_jobs_claimable ON jobs (status, id)
    WHERE owner IS NOT NULL AND status IN ('pending', 'running');

CREATE INDEX IF NOT EXISTS sopm_public_jobs_expiry ON jobs (completed_at)
    WHERE owner LIKE 'guest-%' OR owner LIKE 'oidc-%';

CREATE TABLE IF NOT EXISTS submission_limits (
    bucket TEXT NOT NULL,
    window_start TIMESTAMPTZ NOT NULL,
    accepted INT NOT NULL,
    PRIMARY KEY (bucket, window_start)
);

CREATE INDEX IF NOT EXISTS sopm_submission_window ON submission_limits (window_start);

CREATE TABLE IF NOT EXISTS workflows (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    owner TEXT NOT NULL,
    name VARCHAR(100) NOT NULL,
    steps JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (owner, name)
);
