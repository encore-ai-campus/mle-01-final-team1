
CREATE TABLE IF NOT EXISTS public.profile_change_requests (
    change_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    user_id UUID NOT NULL
        REFERENCES public.users(id) ON DELETE CASCADE,

    domain TEXT NOT NULL
        CHECK (domain IN ('basic', 'financial')),

    field_name TEXT NOT NULL,

    operation TEXT NOT NULL
        CHECK (operation IN ('create', 'update')),

    proposed_value JSONB NOT NULL,

    expected_version INTEGER NOT NULL
        CHECK (expected_version >= 1),

    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_profile_change_requests_user
ON public.profile_change_requests (user_id, status);
