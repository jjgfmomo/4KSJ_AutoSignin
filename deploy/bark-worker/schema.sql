CREATE TABLE IF NOT EXISTS devices (
  key TEXT PRIMARY KEY,
  token TEXT NOT NULL,
  device_type TEXT NOT NULL DEFAULT 'ios',
  updated_at INTEGER NOT NULL
);