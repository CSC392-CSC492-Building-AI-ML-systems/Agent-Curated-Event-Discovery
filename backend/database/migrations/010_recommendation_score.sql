-- Apply before deploying semantic score reuse. No new Jev calls are made here.
BEGIN;
CREATE TABLE IF NOT EXISTS public.recommendation_score (
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES public.event(id) ON DELETE CASCADE,
    input_hash VARCHAR(64) NOT NULL CHECK (input_hash ~ '^[0-9a-f]{64}$'),
    score DOUBLE PRECISION NOT NULL CHECK (score >= 0 AND score <= 4),
    confidence DOUBLE PRECISION NOT NULL CHECK (confidence >= 0 AND confidence <= 1),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, event_id)
);
ALTER TABLE public.recommendation_score ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.recommendation_score FROM PUBLIC, anon, authenticated;
COMMENT ON TABLE public.recommendation_score IS
    'Backend-only Jev content judgments. One entry per account/event; SHA-256 fingerprint covers semantic inputs, model and rubric. Reused for up to 24 hours; local constraints are always recomputed.';
COMMIT;
