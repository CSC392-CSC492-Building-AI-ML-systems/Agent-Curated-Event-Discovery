-- Apply after 007_recommendation_rank.sql, once approved by the team.
BEGIN;
CREATE TABLE IF NOT EXISTS public.event_rejection (
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES public.event(id) ON DELETE CASCADE,
    reason VARCHAR(20) CHECK (reason IS NULL OR reason IN ('not_interested', 'date', 'location', 'price')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, event_id)
);
-- Preserve existing hide-only feedback. No topic inference is made from these rows.
INSERT INTO public.event_rejection (user_id, event_id)
SELECT user_id, event_id FROM public.user_recommended_events WHERE rejected IS TRUE
ON CONFLICT (user_id, event_id) DO NOTHING;
ALTER TABLE public.event_rejection ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.event_rejection FROM anon, authenticated;
COMMENT ON TABLE public.event_rejection IS
    'Durable optional recommendation feedback. Access via authenticated FastAPI only; delete the row to Undo.';
COMMIT;
