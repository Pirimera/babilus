-- Console administrators. Passwords are hashed and TOTP secrets encrypted before they arrive here.
CREATE TABLE IF NOT EXISTS console_users (
  id               UUID PRIMARY KEY,
  username         TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9][a-z0-9._-]{2,63}$'),
  role             TEXT NOT NULL CHECK (role IN ('viewer','operator','admin')),
  password_hash    TEXT CHECK (password_hash LIKE '$argon2id$%'),
  totp_secret      BYTEA NOT NULL,
  totp_key_version TEXT NOT NULL,
  -- The last accepted time step. A code works once.
  totp_last_step   BIGINT,
  setup_digest     BYTEA UNIQUE CHECK (octet_length(setup_digest) = 32),
  setup_expires_at TIMESTAMPTZ,
  disabled_at      TIMESTAMPTZ,
  created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_sign_in_at  TIMESTAMPTZ,
  CONSTRAINT console_users_setup_pair CHECK ((setup_digest IS NULL) = (setup_expires_at IS NULL)),
  CONSTRAINT console_users_setup_once CHECK (setup_digest IS NULL OR password_hash IS NULL)
);

-- Revoking a session deletes its row.
CREATE TABLE IF NOT EXISTS console_sessions (
  token_digest BYTEA PRIMARY KEY CHECK (octet_length(token_digest) = 32),
  user_id      UUID NOT NULL REFERENCES console_users(id) ON DELETE CASCADE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at   TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS console_sessions_user ON console_sessions (user_id);
