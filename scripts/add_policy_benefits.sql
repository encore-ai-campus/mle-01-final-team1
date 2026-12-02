BEGIN;

ALTER TABLE public.financial_profiles
ADD COLUMN IF NOT EXISTS policy_benefits JSONB;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conrelid = 'public.financial_profiles'::regclass
          AND conname = 'policy_benefits_array_check'
    ) THEN
        ALTER TABLE public.financial_profiles
        ADD CONSTRAINT policy_benefits_array_check
        CHECK (
            policy_benefits IS NULL
            OR jsonb_typeof(policy_benefits) = 'array'
        );
    END IF;
END $$;

COMMIT;