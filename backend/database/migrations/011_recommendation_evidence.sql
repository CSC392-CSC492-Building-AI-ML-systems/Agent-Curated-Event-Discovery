-- Apply before deploying the evidence API. Existing rows remain unannotated
-- until regenerated; this migration makes no model calls or access changes.
BEGIN;
ALTER TABLE public.user_recommended_events
    ADD COLUMN IF NOT EXISTS evidence JSONB;
COMMENT ON COLUMN public.user_recommended_events.evidence IS
    'Versioned account-specific ranking evidence, published atomically with rank. NULL means legacy/unannotated. Backend-generated; not a personalised description.';
COMMIT;
