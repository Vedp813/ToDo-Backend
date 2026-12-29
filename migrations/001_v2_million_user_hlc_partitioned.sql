-- To-Done v2.0 Million-User PostgreSQL Reference Schema
-- Hash-Partitioned habit_entries (8 partitions) + Monotonic Per-User HLC Delta Cursor Index

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE IF NOT EXISTS users (
  id VARCHAR(36) PRIMARY KEY DEFAULT gen_random_uuid()::text,
  email CITEXT UNIQUE NOT NULL,
  password_hash TEXT,
  firebase_uid VARCHAR(128) UNIQUE,
  name VARCHAR(120) NOT NULL DEFAULT 'Habit Builder',
  theme_mode VARCHAR(24) NOT NULL DEFAULT 'dark',
  week_start_day SMALLINT NOT NULL DEFAULT 1,
  next_sync_seq BIGINT NOT NULL DEFAULT 1,
  reset_token_hash VARCHAR(255),
  reset_token_expires_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS habits (
  id VARCHAR(64) PRIMARY KEY,
  user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  name VARCHAR(120) NOT NULL,
  description VARCHAR(280) NOT NULL DEFAULT '',
  icon VARCHAR(48) NOT NULL DEFAULT 'bolt',
  color VARCHAR(16) NOT NULL DEFAULT '#8B5CF6',
  habit_mode VARCHAR(12) NOT NULL CHECK (habit_mode IN ('build', 'quit')),
  tracking_type VARCHAR(16) NOT NULL CHECK (tracking_type IN ('boolean', 'count', 'measurement')),
  target_value DOUBLE PRECISION NOT NULL CHECK (target_value > 0),
  unit VARCHAR(32) NOT NULL DEFAULT '',
  frequency_type VARCHAR(24) NOT NULL DEFAULT 'daily',
  frequency_target INT NOT NULL DEFAULT 7,
  frequency_days VARCHAR(32) NOT NULL DEFAULT '1,2,3,4,5,6,7',
  category VARCHAR(48) NOT NULL DEFAULT 'General',
  reminder_time VARCHAR(10),
  quit_started_at TIMESTAMPTZ,
  last_slip_at TIMESTAMPTZ,
  streak_shields SMALLINT NOT NULL DEFAULT 0,
  last_shield_milestone INT NOT NULL DEFAULT 0,
  paused_until VARCHAR(10),
  health_metric VARCHAR(48),
  sort_order INT NOT NULL DEFAULT 0,
  is_archived BOOLEAN NOT NULL DEFAULT FALSE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  sync_seq BIGINT NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_habits_user_seq ON habits (user_id, sync_seq);

CREATE TABLE IF NOT EXISTS habit_entries (
  id VARCHAR(64) NOT NULL,
  user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  habit_id VARCHAR(64) NOT NULL REFERENCES habits(id) ON DELETE CASCADE,
  date VARCHAR(10) NOT NULL,
  value DOUBLE PRECISION NOT NULL CHECK (value >= 0),
  entry_kind VARCHAR(16) NOT NULL DEFAULT 'progress' CHECK (entry_kind IN ('progress', 'shield', 'rest', 'slip')),
  trigger_tag VARCHAR(32),
  note VARCHAR(2000),
  deleted_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  sync_seq BIGINT NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, habit_id, date)
) PARTITION BY HASH (user_id);

CREATE TABLE IF NOT EXISTS habit_entries_p0 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 0);
CREATE TABLE IF NOT EXISTS habit_entries_p1 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 1);
CREATE TABLE IF NOT EXISTS habit_entries_p2 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 2);
CREATE TABLE IF NOT EXISTS habit_entries_p3 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 3);
CREATE TABLE IF NOT EXISTS habit_entries_p4 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 4);
CREATE TABLE IF NOT EXISTS habit_entries_p5 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 5);
CREATE TABLE IF NOT EXISTS habit_entries_p6 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 6);
CREATE TABLE IF NOT EXISTS habit_entries_p7 PARTITION OF habit_entries FOR VALUES WITH (MODULUS 8, REMAINDER 7);

CREATE INDEX IF NOT EXISTS idx_entries_user_seq ON habit_entries (user_id, sync_seq);
