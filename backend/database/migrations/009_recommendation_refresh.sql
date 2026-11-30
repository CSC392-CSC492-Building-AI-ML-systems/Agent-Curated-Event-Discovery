-- Apply before deploying automatic recommendation refresh. No existing jobs are queued.
BEGIN;
CREATE TABLE IF NOT EXISTS public.recommendation_refresh (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    requested_version BIGINT NOT NULL DEFAULT 1,
    completed_version BIGINT NOT NULL DEFAULT 0,
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    claimed_version BIGINT,
    claim_token UUID,
    lease_expires_at TIMESTAMPTZ,
    error VARCHAR(200),
    CHECK (completed_version >= 0 AND requested_version >= completed_version),
    CHECK (claimed_version IS NULL OR claimed_version <= requested_version)
);
CREATE INDEX IF NOT EXISTS recommendation_refresh_pending_idx
ON public.recommendation_refresh (requested_at, user_id)
WHERE requested_version > completed_version;
ALTER TABLE public.recommendation_refresh ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.recommendation_refresh FROM PUBLIC, anon, authenticated;
COMMENT ON TABLE public.recommendation_refresh IS
    'Backend-only, versioned recommendation refresh queue. Settings writes enqueue transactionally; worker leases prevent duplicate claims.';
COMMIT;
