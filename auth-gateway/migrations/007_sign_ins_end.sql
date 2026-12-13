-- The moment from which the sign-ins of a person count. Those from before it have ended. No row: all count.
CREATE TABLE IF NOT EXISTS auth_gateway.sign_ins (
    user_id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    valid_from TIMESTAMPTZ NOT NULL
);

-- Wrong codes of the second factor. They count for the person and for the step between password and code.
CREATE TABLE IF NOT EXISTS auth_gateway.wrong_codes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    challenge_id TEXT NOT NULL,
    tried_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_wrong_codes_user ON auth_gateway.wrong_codes(user_id, tried_at);
