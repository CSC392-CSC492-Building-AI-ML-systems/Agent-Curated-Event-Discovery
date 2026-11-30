-- Apply before deploying the recommendation model and endpoint changes.
BEGIN;

ALTER TABLE public.user_recommended_events
    ADD COLUMN IF NOT EXISTS rank_position INTEGER CHECK (rank_position > 0);

COMMENT ON COLUMN public.user_recommended_events.rank_position IS
    'One-based recommendation order. NULL identifies legacy rows without a stored rank.';

COMMIT;
