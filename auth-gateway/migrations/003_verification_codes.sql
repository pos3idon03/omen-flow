CREATE TABLE IF NOT EXISTS auth_gateway.verification_codes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    code TEXT NOT NULL,
    purpose TEXT NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_verification_codes_user_purpose
    ON auth_gateway.verification_codes(user_id, purpose, expires_at);

CREATE INDEX IF NOT EXISTS idx_verification_codes_code_purpose
    ON auth_gateway.verification_codes(code, purpose);
