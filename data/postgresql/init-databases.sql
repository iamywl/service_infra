-- =============================================================================
-- E-Commerce Platform - Database Initialization Script
-- =============================================================================
-- Executed once on first PostgreSQL boot via initdb.
-- Creates 7 databases, each with its own schema, tables, indexes, and types.
--
-- Naming conventions:
--   - Tables: snake_case, plural nouns
--   - Primary keys: <table>_id (UUID)
--   - Timestamps: created_at / updated_at (with trigger)
--   - Soft delete: deleted_at (nullable)
--   - ENUM types: prefixed with the domain (e.g. order_status)
-- =============================================================================

-- Helper: reusable updated_at trigger function (created in each database)
-- We define it here as a template; each database section re-creates it.

-- #############################################################################
-- 1. user_db
-- #############################################################################
CREATE DATABASE user_db;
\connect user_db;

-- Trigger function for updated_at
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE membership_tier AS ENUM ('BASIC', 'SILVER', 'GOLD', 'PLATINUM', 'VIP');
CREATE TYPE auth_provider    AS ENUM ('LOCAL', 'GOOGLE', 'KAKAO', 'NAVER', 'APPLE');

-- ---- users ------------------------------------------------------------------
CREATE TABLE users (
  user_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) NOT NULL,
  password_hash VARCHAR(255),                       -- NULL for social-login users
  name          VARCHAR(100) NOT NULL,
  phone         VARCHAR(20),
  provider      auth_provider NOT NULL DEFAULT 'LOCAL',
  provider_id   VARCHAR(255),                       -- external OAuth subject ID
  is_active     BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at    TIMESTAMPTZ,

  CONSTRAINT uq_users_email UNIQUE (email)
);

CREATE INDEX idx_users_provider ON users (provider, provider_id) WHERE provider_id IS NOT NULL;
CREATE INDEX idx_users_phone    ON users (phone)                 WHERE phone IS NOT NULL;

CREATE TRIGGER trg_users_updated_at
  BEFORE UPDATE ON users FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- addresses --------------------------------------------------------------
CREATE TABLE addresses (
  address_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  label         VARCHAR(50),                         -- e.g. "Home", "Office"
  recipient     VARCHAR(100) NOT NULL,
  phone         VARCHAR(20) NOT NULL,
  zip_code      VARCHAR(10) NOT NULL,
  address_line1 VARCHAR(255) NOT NULL,               -- road-name address
  address_line2 VARCHAR(255),                        -- detail / dong-ho
  is_default    BOOLEAN NOT NULL DEFAULT FALSE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_addresses_user ON addresses (user_id);

CREATE TRIGGER trg_addresses_updated_at
  BEFORE UPDATE ON addresses FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- user_memberships -------------------------------------------------------
CREATE TABLE user_memberships (
  membership_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  tier          membership_tier NOT NULL DEFAULT 'BASIC',
  points        INTEGER NOT NULL DEFAULT 0,
  tier_expires  TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_membership_user UNIQUE (user_id)
);

CREATE TRIGGER trg_user_memberships_updated_at
  BEFORE UPDATE ON user_memberships FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- auth_tokens ------------------------------------------------------------
CREATE TABLE auth_tokens (
  token_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  token_hash    VARCHAR(512) NOT NULL,               -- hashed refresh token
  device_info   VARCHAR(255),
  ip_address    INET,
  expires_at    TIMESTAMPTZ NOT NULL,
  revoked_at    TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_auth_tokens_user    ON auth_tokens (user_id);
CREATE INDEX idx_auth_tokens_expires ON auth_tokens (expires_at) WHERE revoked_at IS NULL;


-- #############################################################################
-- 2. product_db
-- #############################################################################
CREATE DATABASE product_db;
\connect product_db;

CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE product_status AS ENUM ('DRAFT', 'ACTIVE', 'INACTIVE', 'DISCONTINUED');
CREATE TYPE deal_type      AS ENUM ('PERCENTAGE', 'FIXED_AMOUNT', 'BUY_X_GET_Y');

-- ---- categories -------------------------------------------------------------
CREATE TABLE categories (
  category_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  parent_id   UUID REFERENCES categories(category_id),
  name        VARCHAR(100) NOT NULL,
  slug        VARCHAR(120) NOT NULL,
  depth       SMALLINT NOT NULL DEFAULT 0,
  sort_order  INTEGER NOT NULL DEFAULT 0,
  is_active   BOOLEAN NOT NULL DEFAULT TRUE,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_categories_slug UNIQUE (slug)
);

CREATE INDEX idx_categories_parent ON categories (parent_id);

CREATE TRIGGER trg_categories_updated_at
  BEFORE UPDATE ON categories FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- products ---------------------------------------------------------------
CREATE TABLE products (
  product_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  category_id  UUID REFERENCES categories(category_id),
  name         VARCHAR(255) NOT NULL,
  slug         VARCHAR(280) NOT NULL,
  description  TEXT,
  brand        VARCHAR(100),
  status       product_status NOT NULL DEFAULT 'DRAFT',
  base_price   NUMERIC(12,2) NOT NULL,
  currency     CHAR(3) NOT NULL DEFAULT 'KRW',
  weight_g     INTEGER,                              -- grams, for shipping calc
  tags         TEXT[],                                -- array of tags for search
  metadata     JSONB,                                -- flexible attributes
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at   TIMESTAMPTZ,

  CONSTRAINT uq_products_slug UNIQUE (slug),
  CONSTRAINT chk_products_price CHECK (base_price >= 0)
);

CREATE INDEX idx_products_category ON products (category_id);
CREATE INDEX idx_products_status   ON products (status) WHERE deleted_at IS NULL;
CREATE INDEX idx_products_tags     ON products USING GIN (tags);
CREATE INDEX idx_products_metadata ON products USING GIN (metadata jsonb_path_ops);

CREATE TRIGGER trg_products_updated_at
  BEFORE UPDATE ON products FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- skus (stock-keeping units / variants) ----------------------------------
CREATE TABLE skus (
  sku_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
  sku_code     VARCHAR(50) NOT NULL,
  options      JSONB NOT NULL DEFAULT '{}',           -- e.g. {"color":"red","size":"L"}
  price_offset NUMERIC(12,2) NOT NULL DEFAULT 0,     -- added to base_price
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_skus_code UNIQUE (sku_code)
);

CREATE INDEX idx_skus_product ON skus (product_id);

CREATE TRIGGER trg_skus_updated_at
  BEFORE UPDATE ON skus FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- inventory --------------------------------------------------------------
CREATE TABLE inventory (
  inventory_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  sku_id        UUID NOT NULL REFERENCES skus(sku_id) ON DELETE CASCADE,
  quantity      INTEGER NOT NULL DEFAULT 0,
  reserved      INTEGER NOT NULL DEFAULT 0,           -- held for pending orders
  warehouse     VARCHAR(50) NOT NULL DEFAULT 'DEFAULT',
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_inventory_sku_wh UNIQUE (sku_id, warehouse),
  CONSTRAINT chk_inventory_qty   CHECK (quantity >= 0),
  CONSTRAINT chk_inventory_rsv   CHECK (reserved >= 0 AND reserved <= quantity)
);

CREATE TRIGGER trg_inventory_updated_at
  BEFORE UPDATE ON inventory FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- pricing_rules ----------------------------------------------------------
CREATE TABLE pricing_rules (
  rule_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID REFERENCES products(product_id) ON DELETE CASCADE,
  category_id  UUID REFERENCES categories(category_id) ON DELETE CASCADE,
  min_qty      INTEGER NOT NULL DEFAULT 1,
  discount_pct NUMERIC(5,2),                          -- e.g. 10.00 = 10%
  fixed_price  NUMERIC(12,2),
  priority     SMALLINT NOT NULL DEFAULT 0,
  starts_at    TIMESTAMPTZ NOT NULL,
  ends_at      TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  -- At least one target must be specified
  CONSTRAINT chk_pricing_target CHECK (product_id IS NOT NULL OR category_id IS NOT NULL)
);

CREATE INDEX idx_pricing_rules_product  ON pricing_rules (product_id)  WHERE product_id IS NOT NULL;
CREATE INDEX idx_pricing_rules_category ON pricing_rules (category_id) WHERE category_id IS NOT NULL;
CREATE INDEX idx_pricing_rules_dates    ON pricing_rules (starts_at, ends_at);

-- ---- deals ------------------------------------------------------------------
CREATE TABLE deals (
  deal_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name         VARCHAR(200) NOT NULL,
  deal_type    deal_type NOT NULL,
  value        NUMERIC(12,2) NOT NULL,                -- percentage or amount
  conditions   JSONB,                                 -- eligibility rules
  starts_at    TIMESTAMPTZ NOT NULL,
  ends_at      TIMESTAMPTZ NOT NULL,
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_deals_dates CHECK (ends_at > starts_at)
);

CREATE TRIGGER trg_deals_updated_at
  BEFORE UPDATE ON deals FOR EACH ROW EXECUTE FUNCTION update_updated_at();


-- #############################################################################
-- 3. order_db
-- #############################################################################
CREATE DATABASE order_db;
\connect order_db;

CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE order_status AS ENUM (
  'PENDING',          -- just created, awaiting payment
  'CONFIRMED',        -- payment received
  'PREPARING',        -- warehouse picking
  'SHIPPED',          -- handed to carrier
  'DELIVERED',        -- confirmed delivered
  'CANCELLED',        -- cancelled before shipment
  'RETURN_REQUESTED', -- buyer initiated return
  'RETURNED',         -- return completed
  'REFUNDED'          -- money returned
);

-- ---- orders -----------------------------------------------------------------
CREATE TABLE orders (
  order_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id        UUID NOT NULL,                       -- FK managed at app level (cross-db)
  order_number   VARCHAR(30) NOT NULL,                -- human-readable, e.g. ORD-20260318-00001
  status         order_status NOT NULL DEFAULT 'PENDING',
  total_amount   NUMERIC(14,2) NOT NULL,
  discount       NUMERIC(14,2) NOT NULL DEFAULT 0,
  shipping_fee   NUMERIC(10,2) NOT NULL DEFAULT 0,
  final_amount   NUMERIC(14,2) NOT NULL,
  currency       CHAR(3) NOT NULL DEFAULT 'KRW',
  shipping_addr  JSONB NOT NULL,                      -- snapshot of address at order time
  note           TEXT,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_orders_number UNIQUE (order_number),
  CONSTRAINT chk_orders_amounts CHECK (
    total_amount >= 0 AND discount >= 0 AND shipping_fee >= 0 AND final_amount >= 0
  )
);

CREATE INDEX idx_orders_user   ON orders (user_id);
CREATE INDEX idx_orders_status ON orders (status);
CREATE INDEX idx_orders_date   ON orders (created_at DESC);

CREATE TRIGGER trg_orders_updated_at
  BEFORE UPDATE ON orders FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- order_items ------------------------------------------------------------
CREATE TABLE order_items (
  item_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     UUID NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
  product_id   UUID NOT NULL,                         -- cross-db reference
  sku_id       UUID NOT NULL,                         -- cross-db reference
  product_name VARCHAR(255) NOT NULL,                 -- snapshot
  sku_options  JSONB,                                 -- snapshot
  quantity     INTEGER NOT NULL,
  unit_price   NUMERIC(12,2) NOT NULL,
  subtotal     NUMERIC(14,2) NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_order_items_qty   CHECK (quantity > 0),
  CONSTRAINT chk_order_items_price CHECK (unit_price >= 0)
);

CREATE INDEX idx_order_items_order ON order_items (order_id);

-- ---- cart_items (transient; cleaned up periodically) ------------------------
CREATE TABLE cart_items (
  cart_item_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id      UUID NOT NULL,
  product_id   UUID NOT NULL,
  sku_id       UUID NOT NULL,
  quantity     INTEGER NOT NULL DEFAULT 1,
  added_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_cart_user_sku UNIQUE (user_id, sku_id),
  CONSTRAINT chk_cart_qty     CHECK (quantity > 0)
);

CREATE INDEX idx_cart_items_user ON cart_items (user_id);

CREATE TRIGGER trg_cart_items_updated_at
  BEFORE UPDATE ON cart_items FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- order_state_history (append-only audit log) ----------------------------
CREATE TABLE order_state_history (
  history_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     UUID NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
  from_status  order_status,                          -- NULL for initial state
  to_status    order_status NOT NULL,
  changed_by   UUID,                                  -- user or system actor
  reason       TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_order_history_order ON order_state_history (order_id, created_at);


-- #############################################################################
-- 4. payment_db
-- #############################################################################
-- Design: append-only audit tables. Updates are discouraged; new rows record
-- every state change for full traceability.
CREATE DATABASE payment_db;
\connect payment_db;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE payment_status      AS ENUM ('INITIATED', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED');
CREATE TYPE payment_method      AS ENUM ('CREDIT_CARD', 'BANK_TRANSFER', 'VIRTUAL_ACCOUNT', 'KAKAO_PAY', 'NAVER_PAY', 'TOSS');
CREATE TYPE transaction_type    AS ENUM ('CHARGE', 'CAPTURE', 'CANCEL', 'PARTIAL_CANCEL');
CREATE TYPE refund_status       AS ENUM ('REQUESTED', 'PROCESSING', 'COMPLETED', 'REJECTED');

-- ---- payments ---------------------------------------------------------------
CREATE TABLE payments (
  payment_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       UUID NOT NULL,                       -- cross-db
  user_id        UUID NOT NULL,                       -- cross-db
  method         payment_method NOT NULL,
  status         payment_status NOT NULL DEFAULT 'INITIATED',
  amount         NUMERIC(14,2) NOT NULL,
  currency       CHAR(3) NOT NULL DEFAULT 'KRW',
  pg_provider    VARCHAR(50),                         -- e.g. "toss_payments", "nice_pay"
  pg_tx_id       VARCHAR(255),                        -- PG transaction reference
  metadata       JSONB,                               -- raw PG response, etc.
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  -- Append-only: no updated_at. New rows in transactions table track changes.
  CONSTRAINT chk_payments_amount CHECK (amount > 0)
);

CREATE INDEX idx_payments_order ON payments (order_id);
CREATE INDEX idx_payments_user  ON payments (user_id);

-- ---- transactions (append-only ledger) --------------------------------------
CREATE TABLE transactions (
  transaction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id     UUID NOT NULL REFERENCES payments(payment_id),
  tx_type        transaction_type NOT NULL,
  amount         NUMERIC(14,2) NOT NULL,
  status         payment_status NOT NULL,
  pg_response    JSONB,                               -- raw PG callback payload
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_tx_amount CHECK (amount > 0)
);

CREATE INDEX idx_transactions_payment ON transactions (payment_id, created_at);

-- ---- refunds (append-only) --------------------------------------------------
CREATE TABLE refunds (
  refund_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id    UUID NOT NULL REFERENCES payments(payment_id),
  order_id      UUID NOT NULL,
  amount        NUMERIC(14,2) NOT NULL,
  reason        TEXT NOT NULL,
  status        refund_status NOT NULL DEFAULT 'REQUESTED',
  pg_refund_id  VARCHAR(255),
  processed_at  TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_refunds_amount CHECK (amount > 0)
);

CREATE INDEX idx_refunds_payment ON refunds (payment_id);
CREATE INDEX idx_refunds_order   ON refunds (order_id);


-- #############################################################################
-- 5. delivery_db
-- #############################################################################
CREATE DATABASE delivery_db;
\connect delivery_db;

CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE shipment_status AS ENUM (
  'PENDING',       -- label created
  'PICKED_UP',     -- carrier picked up
  'IN_TRANSIT',
  'OUT_FOR_DELIVERY',
  'DELIVERED',
  'FAILED_ATTEMPT',
  'RETURNED_TO_SENDER'
);

CREATE TYPE tracking_event_type AS ENUM (
  'INFO', 'PICKUP', 'DEPARTURE', 'ARRIVAL', 'DELIVERY', 'EXCEPTION'
);

-- ---- shipping_methods -------------------------------------------------------
CREATE TABLE shipping_methods (
  method_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  carrier       VARCHAR(50) NOT NULL,                 -- e.g. "CJ_LOGISTICS", "HANJIN"
  name          VARCHAR(100) NOT NULL,
  base_fee      NUMERIC(10,2) NOT NULL DEFAULT 0,
  free_above    NUMERIC(12,2),                        -- free shipping threshold
  estimated_days SMALLINT NOT NULL DEFAULT 3,
  is_active     BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_shipping_methods_updated_at
  BEFORE UPDATE ON shipping_methods FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- shipments --------------------------------------------------------------
CREATE TABLE shipments (
  shipment_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       UUID NOT NULL,                       -- cross-db
  method_id      UUID REFERENCES shipping_methods(method_id),
  tracking_number VARCHAR(100),
  carrier        VARCHAR(50) NOT NULL,
  status         shipment_status NOT NULL DEFAULT 'PENDING',
  shipped_at     TIMESTAMPTZ,
  delivered_at   TIMESTAMPTZ,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_shipments_order    ON shipments (order_id);
CREATE INDEX idx_shipments_tracking ON shipments (tracking_number) WHERE tracking_number IS NOT NULL;
CREATE INDEX idx_shipments_status   ON shipments (status);

CREATE TRIGGER trg_shipments_updated_at
  BEFORE UPDATE ON shipments FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- tracking_events (append-only) ------------------------------------------
CREATE TABLE tracking_events (
  event_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  shipment_id  UUID NOT NULL REFERENCES shipments(shipment_id) ON DELETE CASCADE,
  event_type   tracking_event_type NOT NULL,
  status       shipment_status NOT NULL,
  location     VARCHAR(255),
  description  TEXT,
  occurred_at  TIMESTAMPTZ NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_tracking_events_shipment ON tracking_events (shipment_id, occurred_at);


-- #############################################################################
-- 6. review_db
-- #############################################################################
CREATE DATABASE review_db;
\connect review_db;

CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE review_status AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'HIDDEN');
CREATE TYPE vote_type     AS ENUM ('HELPFUL', 'NOT_HELPFUL');

-- ---- reviews ----------------------------------------------------------------
CREATE TABLE reviews (
  review_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID NOT NULL,                         -- cross-db
  user_id      UUID NOT NULL,                         -- cross-db
  order_id     UUID,                                  -- optional link to verified purchase
  title        VARCHAR(200),
  body         TEXT NOT NULL,
  images       TEXT[],                                -- array of image URLs
  status       review_status NOT NULL DEFAULT 'PENDING',
  is_verified  BOOLEAN NOT NULL DEFAULT FALSE,        -- purchased the product
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at   TIMESTAMPTZ,

  -- One review per user per product
  CONSTRAINT uq_reviews_user_product UNIQUE (user_id, product_id)
);

CREATE INDEX idx_reviews_product ON reviews (product_id, status);
CREATE INDEX idx_reviews_user    ON reviews (user_id);

CREATE TRIGGER trg_reviews_updated_at
  BEFORE UPDATE ON reviews FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- ratings (separated for fast aggregation) -------------------------------
CREATE TABLE ratings (
  rating_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  review_id    UUID NOT NULL REFERENCES reviews(review_id) ON DELETE CASCADE,
  product_id   UUID NOT NULL,
  overall      SMALLINT NOT NULL,                     -- 1-5 stars
  quality      SMALLINT,
  value_money  SMALLINT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_rating_overall CHECK (overall BETWEEN 1 AND 5),
  CONSTRAINT chk_rating_quality CHECK (quality IS NULL OR quality BETWEEN 1 AND 5),
  CONSTRAINT chk_rating_value   CHECK (value_money IS NULL OR value_money BETWEEN 1 AND 5),
  CONSTRAINT uq_ratings_review  UNIQUE (review_id)
);

CREATE INDEX idx_ratings_product ON ratings (product_id);

-- ---- review_votes -----------------------------------------------------------
CREATE TABLE review_votes (
  vote_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  review_id  UUID NOT NULL REFERENCES reviews(review_id) ON DELETE CASCADE,
  user_id    UUID NOT NULL,
  vote       vote_type NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_votes_user_review UNIQUE (user_id, review_id)
);

CREATE INDEX idx_review_votes_review ON review_votes (review_id);


-- #############################################################################
-- 7. notification_db
-- #############################################################################
CREATE DATABASE notification_db;
\connect notification_db;

CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ---- ENUM types -------------------------------------------------------------
CREATE TYPE notification_channel AS ENUM ('EMAIL', 'SMS', 'PUSH', 'KAKAO_ALIMTALK');
CREATE TYPE notification_type    AS ENUM (
  'ORDER_CONFIRMED', 'ORDER_SHIPPED', 'ORDER_DELIVERED',
  'PAYMENT_COMPLETED', 'PAYMENT_FAILED',
  'PROMOTION', 'PRICE_DROP', 'BACK_IN_STOCK',
  'REVIEW_REMINDER', 'SYSTEM'
);
CREATE TYPE send_status AS ENUM ('PENDING', 'SENT', 'DELIVERED', 'FAILED', 'BOUNCED');

-- ---- notifications ----------------------------------------------------------
CREATE TABLE notifications (
  notification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         UUID NOT NULL,                      -- cross-db
  channel         notification_channel NOT NULL,
  type            notification_type NOT NULL,
  title           VARCHAR(255) NOT NULL,
  body            TEXT NOT NULL,
  data            JSONB,                              -- deep-link info, template vars, etc.
  is_read         BOOLEAN NOT NULL DEFAULT FALSE,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  read_at         TIMESTAMPTZ
);

CREATE INDEX idx_notifications_user    ON notifications (user_id, created_at DESC);
CREATE INDEX idx_notifications_unread  ON notifications (user_id) WHERE is_read = FALSE;

-- ---- notification_preferences -----------------------------------------------
CREATE TABLE notification_preferences (
  pref_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    UUID NOT NULL,
  channel    notification_channel NOT NULL,
  type       notification_type NOT NULL,
  enabled    BOOLEAN NOT NULL DEFAULT TRUE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_notif_pref UNIQUE (user_id, channel, type)
);

CREATE TRIGGER trg_notification_prefs_updated_at
  BEFORE UPDATE ON notification_preferences FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ---- send_logs (append-only delivery audit) ---------------------------------
CREATE TABLE send_logs (
  log_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  notification_id UUID NOT NULL REFERENCES notifications(notification_id),
  channel         notification_channel NOT NULL,
  status          send_status NOT NULL DEFAULT 'PENDING',
  provider        VARCHAR(50),                        -- e.g. "AWS_SES", "ALIGO", "FCM"
  provider_msg_id VARCHAR(255),
  error_message   TEXT,
  attempted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  delivered_at    TIMESTAMPTZ
);

CREATE INDEX idx_send_logs_notification ON send_logs (notification_id);
CREATE INDEX idx_send_logs_status       ON send_logs (status) WHERE status IN ('PENDING', 'FAILED');

-- =============================================================================
-- Initialization complete.
-- =============================================================================
