-- The time step of the last code that an authenticator app was let in with: no code up to it counts again.
ALTER TABLE auth_gateway.two_factor_settings ADD COLUMN IF NOT EXISTS last_totp_step BIGINT;
