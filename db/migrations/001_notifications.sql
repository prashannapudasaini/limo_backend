-- Admin notifications. Written by the server when a booking, message or payment arrives.
-- event_key is unique so a retried request can never create a second notification.
-- migrate:up
CREATE TABLE IF NOT EXISTS notifications (
  id          bigserial PRIMARY KEY,
  type        varchar(50)  NOT NULL,
  title       varchar(255) NOT NULL,
  body        text,
  entity_type varchar(50),
  entity_id   bigint,
  link        varchar(500),
  event_key   varchar(200) NOT NULL UNIQUE,
  created_at  timestamptz  NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_notifications_created      ON notifications (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_type_created ON notifications (type, created_at DESC);

-- Read state is per admin user.
CREATE TABLE IF NOT EXISTS notification_reads (
  notification_id bigint      NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
  user_id         bigint      NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  read_at         timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (notification_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_notification_reads_user ON notification_reads (user_id);

-- migrate:down
DROP TABLE IF EXISTS notification_reads;
DROP TABLE IF EXISTS notifications;
