
CREATE TABLE IF NOT EXISTS public.profile_contract_snapshots (
    baseline_ref UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id UUID NOT NULL
        REFERENCES public.users(id) ON DELETE CASCADE,

    profile_version INTEGER NOT NULL
        CHECK (profile_version >= 1),

    snapshot_data JSONB NOT NULL
        CHECK (jsonb_typeof(snapshot_data) = 'object'),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_profile_contract_snapshots_user
ON public.profile_contract_snapshots (user_id, created_at DESC);
