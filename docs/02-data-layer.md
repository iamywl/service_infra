# 02. 데이터 계층 구축

## 1. PostgreSQL 설치 및 설정

### 1.1 Helm을 이용한 PostgreSQL 설치

서비스별 독립 데이터베이스를 사용하는 Database-per-Service 패턴을 적용한다.

```bash
# Bitnami Helm 저장소 추가
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo update
```

#### PostgreSQL values 파일

`data/postgresql/values.yaml` 참조. 주요 설정:

```yaml
# PostgreSQL 16 - 이커머스 플랫폼
image:
  registry: docker.io
  repository: bitnami/postgresql
  tag: "16.6.0-debian-12-r1"
  pullPolicy: IfNotPresent

architecture: standalone

auth:
  postgresPassword: "changeme-postgres"     # superuser
  username: "ecommerce_admin"               # application-level admin
  password: "changeme-app"                  # application-level password
  database: "postgres"                      # default database (always exists)

primary:
  # initdb - 서비스별 DB 및 스키마 생성 (ConfigMap에서 마운트)
  initdb:
    scriptsConfigMap: "postgresql-init-scripts"

  # PostgreSQL 설정 최적화
  extendedConfiguration: |
    # 연결 설정
    max_connections = 200
    superuser_reserved_connections = 3

    # 메모리
    shared_buffers = 256MB
    effective_cache_size = 512MB
    work_mem = 4MB
    maintenance_work_mem = 64MB

    # WAL 설정
    wal_buffers = 8MB
    min_wal_size = 64MB
    max_wal_size = 256MB
    checkpoint_completion_target = 0.9

    # 쿼리 플래닝
    random_page_cost = 1.1
    effective_io_concurrency = 200

    # 로깅
    log_min_duration_statement = 500
    log_checkpoints = on
    log_connections = on
    log_disconnections = on
    log_lock_waits = on

    # 로케일
    lc_messages = 'en_US.UTF-8'

  resources:
    requests:
      cpu: 250m
      memory: 512Mi
    limits:
      cpu: 500m
      memory: 1Gi

  persistence:
    enabled: true
    size: 10Gi

metrics:
  enabled: true
```

#### PostgreSQL 설치 실행

```bash
# ConfigMap 생성 (init SQL 스크립트)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  create configmap postgresql-init-scripts \
  --from-file=init-databases.sql=data/postgresql/init-databases.sql

# dev 환경 설치
helm install postgresql bitnami/postgresql \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce-data \
  --create-namespace \
  -f data/postgresql/values.yaml

# 설치 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  rollout status statefulset/postgresql --timeout=300s

# Pod 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data get pods -l app.kubernetes.io/name=postgresql
```

#### PostgreSQL 연결 테스트

```bash
# PostgreSQL Pod에 접속하여 DB 목록 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c '\l'

# ecommerce_admin 사용자로 연결 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U ecommerce_admin -d user_db -c 'SELECT 1'
```

### 1.2 서비스별 DB 분리 구조

```
PostgreSQL Instance (ecommerce-data namespace)
├── user_db          (ecommerce_admin)  - 회원 정보
├── product_db       (ecommerce_admin)  - 상품 정보
├── order_db         (ecommerce_admin)  - 주문 정보
├── payment_db       (ecommerce_admin)  - 결제 정보
├── delivery_db      (ecommerce_admin)  - 배송 정보
├── review_db        (ecommerce_admin)  - 리뷰 정보
└── notification_db  (ecommerce_admin)  - 알림 정보
```

### 1.3 각 서비스별 핵심 테이블 스키마

초기화 스크립트(`data/postgresql/init-databases.sql`)에서 각 DB의 테이블, ENUM, 인덱스, 트리거를 생성한다. 모든 DB에 `update_updated_at()` 트리거 함수가 정의되어 `updated_at` 컬럼을 자동 갱신한다.

#### user_db

```sql
-- ENUM types
CREATE TYPE membership_tier AS ENUM ('BASIC', 'SILVER', 'GOLD', 'PLATINUM', 'VIP');
CREATE TYPE auth_provider    AS ENUM ('LOCAL', 'GOOGLE', 'KAKAO', 'NAVER', 'APPLE');

-- 사용자 테이블
CREATE TABLE users (
  user_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  email         VARCHAR(255) NOT NULL,
  password_hash VARCHAR(255),
  name          VARCHAR(100) NOT NULL,
  phone         VARCHAR(20),
  provider      auth_provider NOT NULL DEFAULT 'LOCAL',
  provider_id   VARCHAR(255),
  is_active     BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at    TIMESTAMPTZ,

  CONSTRAINT uq_users_email UNIQUE (email)
);

CREATE INDEX idx_users_provider ON users (provider, provider_id) WHERE provider_id IS NOT NULL;
CREATE INDEX idx_users_phone    ON users (phone)                 WHERE phone IS NOT NULL;

-- 배송지 테이블
CREATE TABLE addresses (
  address_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  label         VARCHAR(50),
  recipient     VARCHAR(100) NOT NULL,
  phone         VARCHAR(20) NOT NULL,
  zip_code      VARCHAR(10) NOT NULL,
  address_line1 VARCHAR(255) NOT NULL,
  address_line2 VARCHAR(255),
  is_default    BOOLEAN NOT NULL DEFAULT FALSE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_addresses_user ON addresses (user_id);

-- 멤버십 테이블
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

-- 인증 토큰 테이블
CREATE TABLE auth_tokens (
  token_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id       UUID NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  token_hash    VARCHAR(512) NOT NULL,
  device_info   VARCHAR(255),
  ip_address    INET,
  expires_at    TIMESTAMPTZ NOT NULL,
  revoked_at    TIMESTAMPTZ,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_auth_tokens_user    ON auth_tokens (user_id);
CREATE INDEX idx_auth_tokens_expires ON auth_tokens (expires_at) WHERE revoked_at IS NULL;
```

#### product_db

```sql
-- ENUM types
CREATE TYPE product_status AS ENUM ('DRAFT', 'ACTIVE', 'INACTIVE', 'DISCONTINUED');
CREATE TYPE deal_type      AS ENUM ('PERCENTAGE', 'FIXED_AMOUNT', 'BUY_X_GET_Y');

-- 카테고리 테이블 (계층 구조)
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

-- 상품 테이블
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
  weight_g     INTEGER,
  tags         TEXT[],
  metadata     JSONB,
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

-- SKU (stock-keeping units / variants) 테이블
CREATE TABLE skus (
  sku_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID NOT NULL REFERENCES products(product_id) ON DELETE CASCADE,
  sku_code     VARCHAR(50) NOT NULL,
  options      JSONB NOT NULL DEFAULT '{}',
  price_offset NUMERIC(12,2) NOT NULL DEFAULT 0,
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_skus_code UNIQUE (sku_code)
);

CREATE INDEX idx_skus_product ON skus (product_id);

-- 재고 테이블
CREATE TABLE inventory (
  inventory_id  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  sku_id        UUID NOT NULL REFERENCES skus(sku_id) ON DELETE CASCADE,
  quantity      INTEGER NOT NULL DEFAULT 0,
  reserved      INTEGER NOT NULL DEFAULT 0,
  warehouse     VARCHAR(50) NOT NULL DEFAULT 'DEFAULT',
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_inventory_sku_wh UNIQUE (sku_id, warehouse),
  CONSTRAINT chk_inventory_qty   CHECK (quantity >= 0),
  CONSTRAINT chk_inventory_rsv   CHECK (reserved >= 0 AND reserved <= quantity)
);

-- 가격 정책 테이블
CREATE TABLE pricing_rules (
  rule_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID REFERENCES products(product_id) ON DELETE CASCADE,
  category_id  UUID REFERENCES categories(category_id) ON DELETE CASCADE,
  min_qty      INTEGER NOT NULL DEFAULT 1,
  discount_pct NUMERIC(5,2),
  fixed_price  NUMERIC(12,2),
  priority     SMALLINT NOT NULL DEFAULT 0,
  starts_at    TIMESTAMPTZ NOT NULL,
  ends_at      TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_pricing_target CHECK (product_id IS NOT NULL OR category_id IS NOT NULL)
);

CREATE INDEX idx_pricing_rules_product  ON pricing_rules (product_id)  WHERE product_id IS NOT NULL;
CREATE INDEX idx_pricing_rules_category ON pricing_rules (category_id) WHERE category_id IS NOT NULL;
CREATE INDEX idx_pricing_rules_dates    ON pricing_rules (starts_at, ends_at);

-- 딜/프로모션 테이블
CREATE TABLE deals (
  deal_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name         VARCHAR(200) NOT NULL,
  deal_type    deal_type NOT NULL,
  value        NUMERIC(12,2) NOT NULL,
  conditions   JSONB,
  starts_at    TIMESTAMPTZ NOT NULL,
  ends_at      TIMESTAMPTZ NOT NULL,
  is_active    BOOLEAN NOT NULL DEFAULT TRUE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_deals_dates CHECK (ends_at > starts_at)
);
```

#### order_db

```sql
-- ENUM types
CREATE TYPE order_status AS ENUM (
  'PENDING', 'CONFIRMED', 'PREPARING', 'SHIPPED',
  'DELIVERED', 'CANCELLED', 'RETURN_REQUESTED', 'RETURNED', 'REFUNDED'
);

-- 주문 테이블
CREATE TABLE orders (
  order_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id        UUID NOT NULL,
  order_number   VARCHAR(30) NOT NULL,
  status         order_status NOT NULL DEFAULT 'PENDING',
  total_amount   NUMERIC(14,2) NOT NULL,
  discount       NUMERIC(14,2) NOT NULL DEFAULT 0,
  shipping_fee   NUMERIC(10,2) NOT NULL DEFAULT 0,
  final_amount   NUMERIC(14,2) NOT NULL,
  currency       CHAR(3) NOT NULL DEFAULT 'KRW',
  shipping_addr  JSONB NOT NULL,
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

-- 주문 항목 테이블
CREATE TABLE order_items (
  item_id      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     UUID NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
  product_id   UUID NOT NULL,
  sku_id       UUID NOT NULL,
  product_name VARCHAR(255) NOT NULL,
  sku_options  JSONB,
  quantity     INTEGER NOT NULL,
  unit_price   NUMERIC(12,2) NOT NULL,
  subtotal     NUMERIC(14,2) NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_order_items_qty   CHECK (quantity > 0),
  CONSTRAINT chk_order_items_price CHECK (unit_price >= 0)
);

CREATE INDEX idx_order_items_order ON order_items (order_id);

-- 장바구니 테이블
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

-- 주문 상태 이력 (append-only audit log)
CREATE TABLE order_state_history (
  history_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id     UUID NOT NULL REFERENCES orders(order_id) ON DELETE CASCADE,
  from_status  order_status,
  to_status    order_status NOT NULL,
  changed_by   UUID,
  reason       TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_order_history_order ON order_state_history (order_id, created_at);
```

#### payment_db

```sql
-- ENUM types
CREATE TYPE payment_status      AS ENUM ('INITIATED', 'PROCESSING', 'COMPLETED', 'FAILED', 'CANCELLED');
CREATE TYPE payment_method      AS ENUM ('CREDIT_CARD', 'BANK_TRANSFER', 'VIRTUAL_ACCOUNT', 'KAKAO_PAY', 'NAVER_PAY', 'TOSS');
CREATE TYPE transaction_type    AS ENUM ('CHARGE', 'CAPTURE', 'CANCEL', 'PARTIAL_CANCEL');
CREATE TYPE refund_status       AS ENUM ('REQUESTED', 'PROCESSING', 'COMPLETED', 'REJECTED');

-- 결제 테이블 (append-only)
CREATE TABLE payments (
  payment_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       UUID NOT NULL,
  user_id        UUID NOT NULL,
  method         payment_method NOT NULL,
  status         payment_status NOT NULL DEFAULT 'INITIATED',
  amount         NUMERIC(14,2) NOT NULL,
  currency       CHAR(3) NOT NULL DEFAULT 'KRW',
  pg_provider    VARCHAR(50),
  pg_tx_id       VARCHAR(255),
  metadata       JSONB,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_payments_amount CHECK (amount > 0)
);

CREATE INDEX idx_payments_order ON payments (order_id);
CREATE INDEX idx_payments_user  ON payments (user_id);

-- 트랜잭션 원장 (append-only)
CREATE TABLE transactions (
  transaction_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  payment_id     UUID NOT NULL REFERENCES payments(payment_id),
  tx_type        transaction_type NOT NULL,
  amount         NUMERIC(14,2) NOT NULL,
  status         payment_status NOT NULL,
  pg_response    JSONB,
  created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_tx_amount CHECK (amount > 0)
);

CREATE INDEX idx_transactions_payment ON transactions (payment_id, created_at);

-- 환불 테이블 (append-only)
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
```

#### delivery_db

```sql
-- ENUM types
CREATE TYPE shipment_status AS ENUM (
  'PENDING', 'PICKED_UP', 'IN_TRANSIT', 'OUT_FOR_DELIVERY',
  'DELIVERED', 'FAILED_ATTEMPT', 'RETURNED_TO_SENDER'
);
CREATE TYPE tracking_event_type AS ENUM (
  'INFO', 'PICKUP', 'DEPARTURE', 'ARRIVAL', 'DELIVERY', 'EXCEPTION'
);

-- 배송 방법 테이블
CREATE TABLE shipping_methods (
  method_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  carrier       VARCHAR(50) NOT NULL,
  name          VARCHAR(100) NOT NULL,
  base_fee      NUMERIC(10,2) NOT NULL DEFAULT 0,
  free_above    NUMERIC(12,2),
  estimated_days SMALLINT NOT NULL DEFAULT 3,
  is_active     BOOLEAN NOT NULL DEFAULT TRUE,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 배송 테이블
CREATE TABLE shipments (
  shipment_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  order_id       UUID NOT NULL,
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

-- 배송 추적 이벤트 (append-only)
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
```

#### review_db

```sql
-- ENUM types
CREATE TYPE review_status AS ENUM ('PENDING', 'APPROVED', 'REJECTED', 'HIDDEN');
CREATE TYPE vote_type     AS ENUM ('HELPFUL', 'NOT_HELPFUL');

-- 리뷰 테이블
CREATE TABLE reviews (
  review_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  product_id   UUID NOT NULL,
  user_id      UUID NOT NULL,
  order_id     UUID,
  title        VARCHAR(200),
  body         TEXT NOT NULL,
  images       TEXT[],
  status       review_status NOT NULL DEFAULT 'PENDING',
  is_verified  BOOLEAN NOT NULL DEFAULT FALSE,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  deleted_at   TIMESTAMPTZ,

  CONSTRAINT uq_reviews_user_product UNIQUE (user_id, product_id)
);

CREATE INDEX idx_reviews_product ON reviews (product_id, status);
CREATE INDEX idx_reviews_user    ON reviews (user_id);

-- 평점 테이블 (빠른 집계를 위해 분리)
CREATE TABLE ratings (
  rating_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  review_id    UUID NOT NULL REFERENCES reviews(review_id) ON DELETE CASCADE,
  product_id   UUID NOT NULL,
  overall      SMALLINT NOT NULL,
  quality      SMALLINT,
  value_money  SMALLINT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT chk_rating_overall CHECK (overall BETWEEN 1 AND 5),
  CONSTRAINT chk_rating_quality CHECK (quality IS NULL OR quality BETWEEN 1 AND 5),
  CONSTRAINT chk_rating_value   CHECK (value_money IS NULL OR value_money BETWEEN 1 AND 5),
  CONSTRAINT uq_ratings_review  UNIQUE (review_id)
);

CREATE INDEX idx_ratings_product ON ratings (product_id);

-- 리뷰 투표 테이블
CREATE TABLE review_votes (
  vote_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  review_id  UUID NOT NULL REFERENCES reviews(review_id) ON DELETE CASCADE,
  user_id    UUID NOT NULL,
  vote       vote_type NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_votes_user_review UNIQUE (user_id, review_id)
);

CREATE INDEX idx_review_votes_review ON review_votes (review_id);
```

#### notification_db

```sql
-- ENUM types
CREATE TYPE notification_channel AS ENUM ('EMAIL', 'SMS', 'PUSH', 'KAKAO_ALIMTALK');
CREATE TYPE notification_type    AS ENUM (
  'ORDER_CONFIRMED', 'ORDER_SHIPPED', 'ORDER_DELIVERED',
  'PAYMENT_COMPLETED', 'PAYMENT_FAILED',
  'PROMOTION', 'PRICE_DROP', 'BACK_IN_STOCK',
  'REVIEW_REMINDER', 'SYSTEM'
);
CREATE TYPE send_status AS ENUM ('PENDING', 'SENT', 'DELIVERED', 'FAILED', 'BOUNCED');

-- 알림 테이블
CREATE TABLE notifications (
  notification_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id         UUID NOT NULL,
  channel         notification_channel NOT NULL,
  type            notification_type NOT NULL,
  title           VARCHAR(255) NOT NULL,
  body            TEXT NOT NULL,
  data            JSONB,
  is_read         BOOLEAN NOT NULL DEFAULT FALSE,
  created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  read_at         TIMESTAMPTZ
);

CREATE INDEX idx_notifications_user    ON notifications (user_id, created_at DESC);
CREATE INDEX idx_notifications_unread  ON notifications (user_id) WHERE is_read = FALSE;

-- 알림 설정 테이블
CREATE TABLE notification_preferences (
  pref_id    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id    UUID NOT NULL,
  channel    notification_channel NOT NULL,
  type       notification_type NOT NULL,
  enabled    BOOLEAN NOT NULL DEFAULT TRUE,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

  CONSTRAINT uq_notif_pref UNIQUE (user_id, channel, type)
);

-- 발송 로그 (append-only)
CREATE TABLE send_logs (
  log_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  notification_id UUID NOT NULL REFERENCES notifications(notification_id),
  channel         notification_channel NOT NULL,
  status          send_status NOT NULL DEFAULT 'PENDING',
  provider        VARCHAR(50),
  provider_msg_id VARCHAR(255),
  error_message   TEXT,
  attempted_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  delivered_at    TIMESTAMPTZ
);

CREATE INDEX idx_send_logs_notification ON send_logs (notification_id);
CREATE INDEX idx_send_logs_status       ON send_logs (status) WHERE status IN ('PENDING', 'FAILED');
```

---

## 2. Redis 설치 및 설정

### 2.1 Helm을 이용한 Redis 설치

`data/redis/values.yaml` 참조. 주요 설정:

```yaml
# Redis 7 - 이커머스 플랫폼 (cache-only, no persistence)
image:
  registry: docker.io
  repository: bitnami/redis
  tag: "7.4.2-debian-12-r0"

architecture: standalone

auth:
  enabled: true
  password: "changeme-redis"

master:
  resources:
    requests:
      cpu: 50m
      memory: 128Mi
    limits:
      cpu: 100m
      memory: 256Mi

  persistence:
    enabled: false

  configuration: |
    # 메모리 정책
    maxmemory 220mb
    maxmemory-policy allkeys-lru

    # 영속성 비활성화 (캐시 전용)
    save ""
    appendonly no

    # 연결 설정
    maxclients 1000
    timeout 300
    tcp-keepalive 60

    # 성능
    hz 10
    lazyfree-lazy-eviction yes
    lazyfree-lazy-expire yes
    lazyfree-lazy-server-del yes

    # 로깅
    loglevel notice

metrics:
  enabled: true
```

```bash
# Redis 설치
helm install redis bitnami/redis \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce-data \
  -f data/redis/values.yaml

# 설치 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  rollout status statefulset/redis-master --timeout=120s
```

### 2.2 논리 DB 분리 전략

Redis의 `SELECT` 명령으로 논리적 DB를 분리한다 (물리적으로는 같은 인스턴스).

| DB 번호 | 서비스 | 용도 |
|---------|--------|------|
| DB 0 | user-service | 사용자 세션 (JWT 토큰 저장) |
| DB 1 | user-service | 사용자 프로필 캐시 |
| DB 2 | product-service | 상품 정보 캐시 |
| DB 3 | product-service | 상품 재고 캐시 |
| DB 4 | order-service | 주문 상태 캐시, Saga 상태 |
| DB 5 | search-service | 인기 검색어 캐시, 자동완성 |
| DB 6 | review-service | 상품 평점 캐시 |
| DB 7 | notification-service | 발송 큐, rate limiting |
| DB 8 | api-gateway | Rate limiting 카운터 |
| DB 15 | 공통 | 분산 락 (Redlock) |

### 2.3 Redis 연결 테스트

```bash
# Redis Pod에 접속하여 PING 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it redis-master-0 -- redis-cli -a changeme-redis PING

# DB 선택 및 키 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it redis-master-0 -- redis-cli -a changeme-redis -n 0 INFO keyspace

# 메모리 사용량 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it redis-master-0 -- redis-cli -a changeme-redis INFO memory
```

### 2.4 서비스에서의 Redis 사용 예시

```python
# services/user-service/src/config.py
import redis.asyncio as redis

REDIS_CONFIG = {
    "host": "redis-master.ecommerce-data.svc.cluster.local",
    "port": 6379,
    "password": "changeme-redis",
    "db": 0,  # 세션용
    "decode_responses": True,
}

# 세션 저장
async def save_session(user_id: str, token: str, ttl: int = 3600):
    r = redis.Redis(**REDIS_CONFIG)
    await r.setex(f"session:{user_id}", ttl, token)

# 캐시 조회 (DB 1)
async def get_cached_profile(user_id: str):
    r = redis.Redis(**{**REDIS_CONFIG, "db": 1})
    return await r.get(f"profile:{user_id}")
```

---

## 3. RabbitMQ 설치 및 설정

### 3.1 Helm을 이용한 RabbitMQ 설치

`data/rabbitmq/values.yaml` 참조. 주요 설정:

```yaml
# RabbitMQ 4.0 - 이커머스 플랫폼
image:
  registry: docker.io
  repository: bitnami/rabbitmq
  tag: "4.0.5-debian-12-r1"

auth:
  username: ecommerce_admin
  password: "changeme-rabbitmq"
  erlangCookie: "changeme-erlang-cookie"

plugins: "rabbitmq_management rabbitmq_shovel rabbitmq_shovel_management"

extraConfiguration: |
  vm_memory_high_watermark.relative = 0.7
  vm_memory_high_watermark_paging_ratio = 0.5
  disk_free_limit.absolute = 256MB
  channel_max = 128
  heartbeat = 60
  default_queue_type = classic
  management.tcp.port = 15672

# definitions.json은 ConfigMap에서 마운트
loadDefinition:
  enabled: true
  existingSecret: ""
extraVolumes:
  - name: rabbitmq-definitions
    configMap:
      name: rabbitmq-definitions
extraVolumeMounts:
  - name: rabbitmq-definitions
    mountPath: /app/definitions.json
    subPath: definitions.json
    readOnly: true

advancedConfiguration: |
  [
    {rabbit, [
      {loopback_users, []}
    ]},
    {rabbitmq_management, [
      {load_definitions, "/app/definitions.json"}
    ]}
  ].

metrics:
  enabled: true
  plugins: "rabbitmq_prometheus"
```

#### definitions.json (ConfigMap으로 마운트)

`data/rabbitmq/definitions.json` 참조. 실제 정의 내용:

```json
{
  "rabbit_version": "4.0.5",
  "users": [
    {
      "name": "ecommerce_admin",
      "password_hash": "",
      "hashing_algorithm": "rabbit_password_hashing_sha256",
      "tags": ["administrator"]
    }
  ],
  "vhosts": [
    { "name": "/" }
  ],
  "permissions": [
    {
      "user": "ecommerce_admin",
      "vhost": "/",
      "configure": ".*",
      "write": ".*",
      "read": ".*"
    }
  ],
  "exchanges": [
    {
      "name": "ecommerce.events",
      "vhost": "/",
      "type": "topic",
      "durable": true,
      "auto_delete": false
    },
    {
      "name": "ecommerce.dlx",
      "vhost": "/",
      "type": "fanout",
      "durable": true,
      "auto_delete": false
    }
  ],
  "queues": [
    { "name": "order.events",          "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "order.events.dlq", "x-message-ttl": 86400000 } },
    { "name": "order.events.dlq",      "vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } },
    { "name": "payment.events",        "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "payment.events.dlq", "x-message-ttl": 86400000 } },
    { "name": "payment.events.dlq",    "vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } },
    { "name": "delivery.events",       "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "delivery.events.dlq", "x-message-ttl": 86400000 } },
    { "name": "delivery.events.dlq",   "vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } },
    { "name": "notification.events",   "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "notification.events.dlq", "x-message-ttl": 86400000 } },
    { "name": "notification.events.dlq","vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } },
    { "name": "search.index",          "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "search.index.dlq", "x-message-ttl": 86400000 } },
    { "name": "search.index.dlq",      "vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } },
    { "name": "inventory.updates",     "vhost": "/", "durable": true, "arguments": { "x-dead-letter-exchange": "ecommerce.dlx", "x-dead-letter-routing-key": "inventory.updates.dlq", "x-message-ttl": 86400000 } },
    { "name": "inventory.updates.dlq", "vhost": "/", "durable": true, "arguments": { "x-message-ttl": 604800000 } }
  ],
  "bindings": [
    { "source": "ecommerce.events", "vhost": "/", "destination": "order.events",        "destination_type": "queue", "routing_key": "order.#" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "order.events",        "destination_type": "queue", "routing_key": "payment.completed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "order.events",        "destination_type": "queue", "routing_key": "payment.failed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "payment.events",      "destination_type": "queue", "routing_key": "order.created" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "payment.events",      "destination_type": "queue", "routing_key": "order.cancelled" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "payment.events",      "destination_type": "queue", "routing_key": "payment.#" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "delivery.events",     "destination_type": "queue", "routing_key": "order.confirmed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "delivery.events",     "destination_type": "queue", "routing_key": "delivery.#" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "order.created" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "order.confirmed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "order.shipped" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "order.delivered" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "payment.completed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "payment.failed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "notification.events", "destination_type": "queue", "routing_key": "delivery.delivered" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "search.index",        "destination_type": "queue", "routing_key": "product.created" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "search.index",        "destination_type": "queue", "routing_key": "product.updated" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "search.index",        "destination_type": "queue", "routing_key": "product.deleted" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "inventory.updates",   "destination_type": "queue", "routing_key": "order.confirmed" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "inventory.updates",   "destination_type": "queue", "routing_key": "order.cancelled" },
    { "source": "ecommerce.events", "vhost": "/", "destination": "inventory.updates",   "destination_type": "queue", "routing_key": "inventory.#" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "order.events.dlq",        "destination_type": "queue", "routing_key": "order.events.dlq" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "payment.events.dlq",      "destination_type": "queue", "routing_key": "payment.events.dlq" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "delivery.events.dlq",     "destination_type": "queue", "routing_key": "delivery.events.dlq" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "notification.events.dlq", "destination_type": "queue", "routing_key": "notification.events.dlq" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "search.index.dlq",        "destination_type": "queue", "routing_key": "search.index.dlq" },
    { "source": "ecommerce.dlx", "vhost": "/", "destination": "inventory.updates.dlq",   "destination_type": "queue", "routing_key": "inventory.updates.dlq" }
  ],
  "policies": [
    { "name": "dlq-ttl", "vhost": "/", "pattern": ".*\\.dlq$", "apply-to": "queues", "priority": 0, "definition": { "message-ttl": 604800000 } }
  ]
}
```

```bash
# ConfigMap 생성 (definitions.json)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  create configmap rabbitmq-definitions \
  --from-file=definitions.json=data/rabbitmq/definitions.json

# RabbitMQ 설치
helm install rabbitmq bitnami/rabbitmq \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce-data \
  -f data/rabbitmq/values.yaml

# 설치 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  rollout status statefulset/rabbitmq --timeout=300s
```

### 3.2 Exchange, Queue, DLX 구조도

```
                         ecommerce.events (topic exchange)
                                    |
          +------------+------------+------------+-------------+------------+
          |            |            |            |             |            |
      order.#    payment.#    delivery.#   product.*    inventory.#    notification
          |            |            |            |             |          (개별 키)
          v            v            v            v             v            v
    order.events  payment.events delivery.events search.index inventory.updates notification.events
          |            |            |            |             |            |
          v            v            v            v             v            v
    (DLX fanout)  (DLX fanout)  (DLX fanout)  (DLX fanout)  (DLX fanout)  (DLX fanout)
          |            |            |            |             |            |
          v            v            v            v             v            v
    order.events  payment.events delivery.events search.index inventory.  notification.
      .dlq          .dlq          .dlq          .dlq      updates.dlq   events.dlq

    처리 실패 시 (nack/reject):
    +------------------------------------------------------------------+
    |  각 queue -> DLX (ecommerce.dlx, fanout) -> 개별 DLQ              |
    |  DLQ 메시지는 7일 보관 후 자동 삭제                                 |
    |  수동 재처리: DLQ에서 메시지를 읽어 원래 큐로 다시 발행                |
    +------------------------------------------------------------------+
```

### 3.3 Exchange/Queue 요약 테이블

| Queue | Routing Key(s) | DLQ | 설명 |
|-------|----------------|-----|------|
| `order.events` | `order.#`, `payment.completed`, `payment.failed` | `order.events.dlq` | 주문 이벤트 + 결제 결과 수신 |
| `payment.events` | `order.created`, `order.cancelled`, `payment.#` | `payment.events.dlq` | 결제 처리 트리거 |
| `delivery.events` | `order.confirmed`, `delivery.#` | `delivery.events.dlq` | 배송 처리 |
| `notification.events` | `order.created/confirmed/shipped/delivered`, `payment.completed/failed`, `delivery.delivered` | `notification.events.dlq` | 알림 발송 |
| `search.index` | `product.created/updated/deleted` | `search.index.dlq` | 검색 인덱스 갱신 |
| `inventory.updates` | `order.confirmed`, `order.cancelled`, `inventory.#` | `inventory.updates.dlq` | 재고 차감/복원 |

### 3.4 RabbitMQ 연결 테스트

```bash
# Exchange 목록 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it rabbitmq-0 -- rabbitmqctl list_exchanges -p /

# Queue 목록 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it rabbitmq-0 -- rabbitmqctl list_queues -p / name messages consumers

# Binding 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it rabbitmq-0 -- rabbitmqctl list_bindings -p /
```

---

## 4. Elasticsearch 설치 및 설정

### 4.1 Helm을 이용한 Elasticsearch 설치

Bitnami Elasticsearch 차트를 사용한다. `data/elasticsearch/values.yaml` 참조.

```bash
# Bitnami Helm 저장소 (이미 추가한 경우 생략)
helm repo add bitnami https://charts.bitnami.com/bitnami
helm repo update
```

주요 설정:

```yaml
# Elasticsearch 8.17 - Bitnami chart
image:
  registry: docker.io
  repository: bitnami/elasticsearch
  tag: "8.17.0-debian-12-r0"

clusterName: ecommerce-search

master:
  replicaCount: 1
  masterOnly: false
  heapSize: 512m

  resources:
    requests:
      memory: 768Mi
      cpu: 250m
    limits:
      memory: 1Gi
      cpu: 500m

  persistence:
    enabled: true
    size: 10Gi

  # nori 한국어 분석기 플러그인 설치 (init container)
  initContainers:
    - name: install-nori-plugin
      image: docker.io/bitnami/elasticsearch:8.17.0-debian-12-r0
      command:
        - /bin/bash
        - -ec
        - |
          if [ ! -d "/opt/bitnami/elasticsearch/plugins/analysis-nori" ]; then
            echo "Installing analysis-nori plugin..."
            /opt/bitnami/elasticsearch/bin/elasticsearch-plugin install \
              --batch analysis-nori
          else
            echo "analysis-nori plugin already installed."
          fi
          cp -r /opt/bitnami/elasticsearch/plugins/* /shared-plugins/ 2>/dev/null || true
      volumeMounts:
        - name: shared-plugins
          mountPath: /shared-plugins

  extraVolumes:
    - name: shared-plugins
      emptyDir: {}
  extraVolumeMounts:
    - name: shared-plugins
      mountPath: /opt/bitnami/elasticsearch/plugins

# 단일 노드 모드: data/coordinating/ingest 비활성화
data:
  replicaCount: 0
coordinating:
  replicaCount: 0
ingest:
  replicaCount: 0

extraConfig:
  discovery.type: single-node
  xpack.security.enabled: "false"
  action.auto_create_index: "true"
  indices.breaker.total.limit: "70%"

extraEnvVars:
  - name: ES_JAVA_OPTS
    value: "-Xms512m -Xmx512m"

service:
  type: ClusterIP
  ports:
    restAPI: 9200
    transport: 9300

metrics:
  enabled: true
```

```bash
# Elasticsearch 설치
helm install elasticsearch bitnami/elasticsearch \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce-data \
  -f data/elasticsearch/values.yaml

# 설치 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  rollout status statefulset/elasticsearch-master --timeout=300s
```

### 4.2 nori 한국어 분석기 설정

Elasticsearch가 준비되면 상품 검색 인덱스를 생성한다.

```bash
# Elasticsearch Pod에서 인덱스 생성
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X PUT "localhost:9200/products" \
  -H 'Content-Type: application/json' -d '
{
  "settings": {
    "number_of_shards": 1,
    "number_of_replicas": 0,
    "analysis": {
      "tokenizer": {
        "nori_tokenizer": {
          "type": "nori_tokenizer",
          "decompound_mode": "mixed",
          "discard_punctuation": true
        }
      },
      "filter": {
        "nori_readingform": {
          "type": "nori_readingform"
        },
        "nori_part_of_speech": {
          "type": "nori_part_of_speech",
          "stoptags": [
            "E", "IC", "J", "MAG", "MAJ", "MM",
            "SP", "SSC", "SSO", "SC", "SE",
            "XPN", "XSA", "XSN", "XSV",
            "UNA", "NA", "VSV"
          ]
        }
      },
      "analyzer": {
        "nori_analyzer": {
          "type": "custom",
          "tokenizer": "nori_tokenizer",
          "filter": [
            "nori_readingform",
            "nori_part_of_speech",
            "lowercase",
            "trim"
          ]
        },
        "nori_search_analyzer": {
          "type": "custom",
          "tokenizer": "nori_tokenizer",
          "filter": [
            "nori_readingform",
            "nori_part_of_speech",
            "lowercase",
            "trim"
          ]
        },
        "autocomplete_analyzer": {
          "type": "custom",
          "tokenizer": "standard",
          "filter": [
            "lowercase",
            "edge_ngram_filter"
          ]
        }
      },
      "filter": {
        "edge_ngram_filter": {
          "type": "edge_ngram",
          "min_gram": 1,
          "max_gram": 20
        }
      }
    }
  },
  "mappings": {
    "properties": {
      "id": { "type": "keyword" },
      "name": {
        "type": "text",
        "analyzer": "nori_analyzer",
        "search_analyzer": "nori_search_analyzer",
        "fields": {
          "keyword": { "type": "keyword" },
          "autocomplete": {
            "type": "text",
            "analyzer": "autocomplete_analyzer",
            "search_analyzer": "standard"
          }
        }
      },
      "description": {
        "type": "text",
        "analyzer": "nori_analyzer"
      },
      "category_name": {
        "type": "text",
        "analyzer": "nori_analyzer",
        "fields": {
          "keyword": { "type": "keyword" }
        }
      },
      "price": { "type": "float" },
      "original_price": { "type": "float" },
      "discount_rate": { "type": "float" },
      "rating_avg": { "type": "float" },
      "review_count": { "type": "integer" },
      "stock_quantity": { "type": "integer" },
      "seller_name": { "type": "keyword" },
      "status": { "type": "keyword" },
      "image_url": { "type": "keyword" },
      "attributes": { "type": "object", "enabled": false },
      "created_at": { "type": "date" },
      "updated_at": { "type": "date" },
      "suggest": {
        "type": "completion",
        "analyzer": "standard"
      }
    }
  }
}'
```

### 4.3 nori 분석기 테스트

```bash
# 한국어 형태소 분석 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X POST "localhost:9200/products/_analyze" \
  -H 'Content-Type: application/json' -d '
{
  "analyzer": "nori_analyzer",
  "text": "삼성전자 갤럭시 S24 울트라 256GB 자급제"
}'

# 예상 출력: ["삼성", "전자", "갤럭시", "s24", "울트라", "256gb", "자급제"]
```

### 4.4 인기 검색어 인덱스

```bash
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X PUT "localhost:9200/popular_searches" \
  -H 'Content-Type: application/json' -d '
{
  "settings": {
    "number_of_shards": 1,
    "number_of_replicas": 0
  },
  "mappings": {
    "properties": {
      "keyword": { "type": "keyword" },
      "count": { "type": "long" },
      "date": { "type": "date" }
    }
  }
}'
```

---

## 5. 백업/복구 전략

### 5.1 PostgreSQL 백업

#### 자동 백업 CronJob

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: postgresql-backup
  namespace: ecommerce-data
spec:
  schedule: "0 3 * * *"  # 매일 새벽 3시 UTC
  concurrencyPolicy: Forbid
  jobTemplate:
    spec:
      template:
        spec:
          nodeSelector:
            kubernetes.io/arch: arm64
          containers:
          - name: pg-backup
            image: docker.io/bitnami/postgresql:16.6.0-debian-12-r1
            env:
            - name: PGPASSWORD
              valueFrom:
                secretKeyRef:
                  name: postgresql-credentials
                  key: password
            command:
            - /bin/bash
            - -c
            - |
              set -euo pipefail
              TIMESTAMP=$(date +%Y%m%d_%H%M%S)
              BACKUP_DIR="/backups/${TIMESTAMP}"
              mkdir -p "${BACKUP_DIR}"

              for DB in user_db product_db order_db payment_db delivery_db review_db notification_db; do
                echo "[$(date)] Backing up ${DB}..."
                pg_dump -h postgresql -U ecommerce_admin -Fc "${DB}" \
                  > "${BACKUP_DIR}/${DB}.dump"
              done

              # 7일 이전 백업 삭제
              find /backups -mindepth 1 -maxdepth 1 -type d -mtime +7 -exec rm -rf {} +
              echo "[$(date)] Backup complete."
            volumeMounts:
            - name: backup-storage
              mountPath: /backups
          volumes:
          - name: backup-storage
            persistentVolumeClaim:
              claimName: postgresql-backup-pvc
          restartPolicy: OnFailure
```

#### 수동 백업

```bash
# 특정 DB 수동 백업
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec postgresql-0 -- pg_dump -U ecommerce_admin -d order_db \
  --format=custom --compress=9 > order_db_backup.dump

# 전체 DB 백업
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec postgresql-0 -- pg_dumpall -U postgres > full_backup.sql
```

#### 복구

```bash
# 특정 DB 복구
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -i postgresql-0 -- pg_restore -U ecommerce_admin -d order_db \
  --clean --if-exists < order_db_backup.dump

# SQL 파일에서 복구
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -i postgresql-0 -- psql -U postgres < full_backup.sql
```

### 5.2 Redis 백업

Redis는 캐시 전용(persistence disabled)으로 구성되어 있어 별도의 백업이 불필요하다. 재시작 시 캐시 데이터는 유실되며, 애플리케이션이 자동으로 캐시를 재구축한다.

```bash
# 캐시 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis INFO memory

# 필요시 수동 캐시 초기화
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis FLUSHALL
```

### 5.3 Elasticsearch 백업

```bash
# 스냅샷 저장소 등록
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X PUT "localhost:9200/_snapshot/backup" \
  -H 'Content-Type: application/json' -d '
{
  "type": "fs",
  "settings": {
    "location": "/opt/bitnami/elasticsearch/snapshots"
  }
}'

# 스냅샷 생성
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X PUT \
  "localhost:9200/_snapshot/backup/snapshot_$(date +%Y%m%d)?wait_for_completion=true"

# 스냅샷에서 복구
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it elasticsearch-master-0 -- curl -X POST \
  "localhost:9200/_snapshot/backup/snapshot_20240101/_restore"
```

---

## 6. 스키마 마이그레이션

### 6.1 Alembic 설정

각 서비스는 독립적인 Alembic 마이그레이션을 관리한다.

```bash
# 서비스 디렉토리에서 Alembic 초기화
cd services/user-service
alembic init alembic

# alembic.ini 수정
# sqlalchemy.url = postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/user_db
```

#### alembic/env.py 설정

```python
from sqlalchemy import engine_from_config, pool
from alembic import context
from src.models import Base  # SQLAlchemy Base 임포트
import os

config = context.config

# 환경 변수에서 DB URL 가져오기
database_url = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/user_db"
)
config.set_main_option("sqlalchemy.url", database_url)

target_metadata = Base.metadata

def run_migrations_online():
    connectable = engine_from_config(
        config.get_section(config.config_ini_section),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata
        )
        with context.begin_transaction():
            context.run_migrations()

run_migrations_online()
```

### 6.2 마이그레이션 실행

```bash
# 새 마이그레이션 생성
alembic revision --autogenerate -m "add_phone_verification_field"

# 마이그레이션 실행
alembic upgrade head

# 마이그레이션 롤백
alembic downgrade -1

# 마이그레이션 이력 확인
alembic history

# 현재 버전 확인
alembic current
```

### 6.3 Kubernetes Job으로 마이그레이션 실행

```yaml
apiVersion: batch/v1
kind: Job
metadata:
  name: user-db-migration
  namespace: ecommerce
spec:
  template:
    spec:
      containers:
      - name: migration
        image: harbor.ecommerce.local/ecommerce/user-service:latest
        command: ["alembic", "upgrade", "head"]
        env:
        - name: DATABASE_URL
          valueFrom:
            secretKeyRef:
              name: user-service-db
              key: url
      restartPolicy: Never
  backoffLimit: 3
```

```bash
# 마이그레이션 Job 실행
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce apply -f migration-job.yaml

# 마이그레이션 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get jobs
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs job/user-db-migration
```

---

## 7. 서비스 연결 문자열 요약

| 서비스 | 연결 문자열 |
|--------|------------|
| PostgreSQL | `postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/{db_name}` |
| Redis | `redis://:changeme-redis@redis-master.ecommerce-data.svc.cluster.local:6379/0` |
| RabbitMQ | `amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq.ecommerce-data.svc.cluster.local:5672/` |
| Elasticsearch | `http://elasticsearch.ecommerce-data.svc.cluster.local:9200` |
