-- pgvector 是可选扩展：当前 schema 没有任何 vector 列，缺失时不应阻断建表。
-- 用 DO 块包住，失败只留 NOTICE，不让整个迁移失败。
DO $$
BEGIN
  CREATE EXTENSION IF NOT EXISTS vector;
EXCEPTION
  WHEN OTHERS THEN
    RAISE NOTICE 'pgvector 扩展不可用，已跳过（当前 schema 未使用向量列）: %', SQLERRM;
END
$$;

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

-- 归档不物理删除（契约 P-08）：归档时置 archived_at，待审队列按 archived_at IS NULL 过滤。
ALTER TABLE reply_decisions ADD COLUMN IF NOT EXISTS archived_at timestamptz;

-- 一条询盘只保留一条决策（覆盖写）。ON CONFLICT (message_id) 依赖这个唯一约束。
-- 先去重再建唯一索引，避免历史库里重复 message_id 导致迁移失败。
DELETE FROM reply_decisions a
      USING reply_decisions b
      WHERE a.id > b.id AND a.message_id = b.message_id;

CREATE UNIQUE INDEX IF NOT EXISTS reply_decisions_message_id_key
  ON reply_decisions (message_id);

CREATE INDEX IF NOT EXISTS reply_decisions_pending_idx
  ON reply_decisions (created_at, message_id)
  WHERE archived_at IS NULL;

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

-- 访问与越权审计（PRD §23.1 表清单 T-11）。
CREATE TABLE IF NOT EXISTS audit_logs (
  id bigserial PRIMARY KEY,
  at timestamptz NOT NULL DEFAULT now(),
  subject text NOT NULL,
  role text NOT NULL,
  method text NOT NULL,
  path text NOT NULL,
  permission text NOT NULL,
  status integer NOT NULL,
  detail text NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS audit_logs_at_idx ON audit_logs (at);

-- 幂等键（契约 P-01）：主键唯一约束是幂等的最终防线，
-- Redis 只是加速层，不能作为唯一判据。
CREATE TABLE IF NOT EXISTS idempotency_keys (
  key text PRIMARY KEY,
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL
);

CREATE INDEX IF NOT EXISTS idempotency_keys_expires_idx ON idempotency_keys (expires_at);

-- 已投递消息（PRD §23.1 表清单 T-11）：留痕"哪条回复在什么时候发出去了"。
CREATE TABLE IF NOT EXISTS outbound_messages (
  id bigserial PRIMARY KEY,
  message_id text NOT NULL,
  channel text NOT NULL,
  body text NOT NULL,
  status text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS outbound_messages_message_id_idx ON outbound_messages (message_id);

