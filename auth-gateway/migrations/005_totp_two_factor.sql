-- Migrate two_factor_settings from SMS-based to TOTP-based 2FA.
-- Existing users with SMS 2FA will need to re-enroll.

-- Disable all existing SMS-based 2FA records so users are forced to re-enroll
UPDATE auth_gateway.two_factor_settings SET is_enabled = FALSE;

-- Drop phone_number column, add TOTP columns
ALTER TABLE auth_gateway.two_factor_settings
    DROP COLUMN IF EXISTS phone_number,
    ADD COLUMN IF NOT EXISTS totp_secret_encrypted TEXT,
    ADD COLUMN IF NOT EXISTS totp_verified BOOLEAN NOT NULL DEFAULT FALSE;

-- Recovery codes table (hashed, one-time use)
CREATE TABLE IF NOT EXISTS auth_gateway.recovery_codes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_recovery_codes_user
    ON auth_gateway.recovery_codes(user_id);

-- Clean up any leftover SMS-based 2FA verification codes
DELETE FROM auth_gateway.verification_codes
WHERE purpose IN ('2fa_setup', '2fa_login');
