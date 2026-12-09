BEGIN;

SET LOCAL lock_timeout = '5s';

ALTER TABLE public.financial_profiles
ADD COLUMN IF NOT EXISTS reported_monthly_savings_capacity_krw BIGINT
    CONSTRAINT financial_profiles_reported_savings_capacity_check
    CHECK (reported_monthly_savings_capacity_krw BETWEEN 0 AND 100000000);

COMMIT;
