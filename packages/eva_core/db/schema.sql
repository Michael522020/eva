CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS inbound_messages (
  message_id text PRIMARY KEY,
  channel text NOT NULL,
  channel_msg_id text NOT NULL,
  received_at timestamptz NOT NULL,
  payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
  customer_id text PRIMARY KEY,
  country_code text NOT NULL,
  tier text NOT NULL,
  is_new boolean NOT NULL,
  language_pref text NOT NULL,
  timezone text NOT NULL,
  payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
  sku text PRIMARY KEY,
  payload jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS quote_rules (
  id text PRIMARY KEY,
  sku text NOT NULL,
  customer_tier text NOT NULL,
  qty_min integer NOT NULL,
  qty_max integer NOT NULL,
  incoterm text NOT NULL,
  currency text NOT NULL,
  unit_price numeric NOT NULL,
  floor_price numeric NOT NULL,
  valid_until timestamptz NOT NULL,
  is_expired boolean NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS quote_rules_active_key
  ON quote_rules (sku, customer_tier, qty_min, qty_max, incoterm, currency)
  WHERE is_expired = false;

CREATE TABLE IF NOT EXISTS certifications (
  sku text NOT NULL,
  cert_name text NOT NULL,
  cert_no text NOT NULL,
  valid_until timestamptz NOT NULL,
  is_expired boolean NOT NULL,
  PRIMARY KEY (sku, cert_name)
);

CREATE TABLE IF NOT EXISTS reply_decisions (
  id bigserial PRIMARY KEY,
  message_id text NOT NULL REFERENCES inbound_messages (message_id),
  action text NOT NULL,
  payload jsonb NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS guard_events (
  id bigserial PRIMARY KEY,
  message_id text NOT NULL,
  flag text NOT NULL,
  detail text NOT NULL,
  prompt_version text NOT NULL,
  model text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS outbound_failures (
  id bigserial PRIMARY KEY,
  message_id text NOT NULL,
  detail text NOT NULL,
  attempts integer NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS kb_replies (
  id bigserial PRIMARY KEY,
  language text NOT NULL,
  intent text NOT NULL,
  tier text NOT NULL,
  body text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS review_feedback (
  id bigserial PRIMARY KEY,
  message_id text NOT NULL,
  reviewer text NOT NULL,
  action text NOT NULL,
  draft_original text NOT NULL,
  draft_final text,
  edit_diff text,
  reject_reason text,
  language text NOT NULL,
  intent text NOT NULL,
  prompt_version text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS few_shot_pool (
  id bigserial PRIMARY KEY,
  language text NOT NULL,
  intent text NOT NULL,
  tier text NOT NULL,
  input_summary text NOT NULL,
  draft_final text NOT NULL,
  reviewer text NOT NULL,
  quality_score numeric NOT NULL,
  prompt_version text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);
