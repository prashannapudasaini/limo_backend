-- Customer accounts: a customer must sign in (with a verified email) to book and pay.
-- Server-side sessions so logout and password changes end sessions immediately. Add-only.
-- migrate:up
CREATE TABLE IF NOT EXISTS customers (
    id bigserial PRIMARY KEY,
    email varchar(255) NOT NULL,
    full_name varchar(150) NOT NULL,
    phone varchar(40),
    password_hash text NOT NULL,
    email_verified_at timestamptz,
    status varchar(20) NOT NULL DEFAULT 'active',
    password_changed_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_customers_email_lower ON customers (lower(email));

CREATE TABLE IF NOT EXISTS customer_sessions (
    id bigserial PRIMARY KEY,
    token_hash char(64) NOT NULL UNIQUE,
    customer_id bigint NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    ip varchar(64),
    user_agent varchar(300),
    revoked_at timestamptz
);
CREATE INDEX IF NOT EXISTS ix_customer_sessions_customer ON customer_sessions (customer_id);

CREATE TABLE IF NOT EXISTS customer_tokens (
    id bigserial PRIMARY KEY,
    customer_id bigint NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
    purpose varchar(30) NOT NULL,
    token_hash char(64) NOT NULL,
    attempts int NOT NULL DEFAULT 0,
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_customer_tokens_lookup ON customer_tokens (customer_id, purpose);

ALTER TABLE bookings ADD COLUMN IF NOT EXISTS customer_id bigint REFERENCES customers(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS ix_bookings_customer ON bookings (customer_id);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS zelle_confirmation varchar(60);
ALTER TABLE bookings ADD COLUMN IF NOT EXISTS zelle_reported_at timestamptz;

-- migrate:down
ALTER TABLE bookings DROP COLUMN IF EXISTS zelle_reported_at;
ALTER TABLE bookings DROP COLUMN IF EXISTS zelle_confirmation;
DROP INDEX IF EXISTS ix_bookings_customer;
ALTER TABLE bookings DROP COLUMN IF EXISTS customer_id;
DROP TABLE IF EXISTS customer_tokens;
DROP TABLE IF EXISTS customer_sessions;
DROP TABLE IF EXISTS customers;
