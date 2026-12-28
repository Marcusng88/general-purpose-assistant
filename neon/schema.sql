CREATE TABLE IF NOT EXISTS guest_workspace (
  token_hash text PRIMARY KEY,
  revision integer NOT NULL DEFAULT 1,
  payload text NOT NULL CHECK (octet_length(payload) <= 350000),
  expires_at timestamptz NOT NULL,
  kind text NOT NULL CHECK (kind IN ('private','quiz'))
);
CREATE INDEX IF NOT EXISTS guest_expiry ON guest_workspace (expires_at);
CREATE TABLE IF NOT EXISTS guest_limits (
  bucket text PRIMARY KEY,
  hits integer NOT NULL,
  reset_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS guest_limits_reset ON guest_limits (reset_at);
