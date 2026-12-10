-- Card gratuities are paid through a separate Stripe Checkout session, created only after the
-- customer chooses an amount. These columns link a gratuity row to that session. Add-only.
-- migrate:up
ALTER TABLE driver_gratuities ADD COLUMN IF NOT EXISTS stripe_session_id varchar(255);
ALTER TABLE driver_gratuities ADD COLUMN IF NOT EXISTS stripe_payment_intent varchar(255);
ALTER TABLE driver_gratuities ADD COLUMN IF NOT EXISTS paid_at timestamptz;
CREATE UNIQUE INDEX IF NOT EXISTS uq_driver_gratuities_session
  ON driver_gratuities (stripe_session_id) WHERE stripe_session_id IS NOT NULL;

-- migrate:down
DROP INDEX IF EXISTS uq_driver_gratuities_session;
ALTER TABLE driver_gratuities DROP COLUMN IF EXISTS paid_at;
ALTER TABLE driver_gratuities DROP COLUMN IF EXISTS stripe_payment_intent;
ALTER TABLE driver_gratuities DROP COLUMN IF EXISTS stripe_session_id;
