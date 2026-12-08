-- One row per Stripe webhook event. The unique event id makes processing idempotent:
-- Stripe retries are recorded once and never applied twice. No card data or payload is stored.
-- migrate:up
CREATE TABLE IF NOT EXISTS payment_events (
  id              bigserial PRIMARY KEY,
  stripe_event_id varchar(255) NOT NULL UNIQUE,
  event_type      varchar(100) NOT NULL,
  booking_id      bigint REFERENCES bookings(id) ON DELETE SET NULL,
  reference_code  varchar(50),
  amount          numeric(10,2),
  currency        varchar(10),
  received_at     timestamptz NOT NULL DEFAULT now(),
  processed_at    timestamptz
);
CREATE INDEX IF NOT EXISTS idx_payment_events_received ON payment_events (received_at DESC);
CREATE INDEX IF NOT EXISTS idx_payment_events_booking  ON payment_events (booking_id);

-- migrate:down
DROP TABLE IF EXISTS payment_events;
