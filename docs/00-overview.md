# 00. 프로젝트 전체 개요

## 1. 프로젝트 소개

쿠팡/지마켓 스타일의 대규모 이커머스 플랫폼을 **FastAPI 마이크로서비스 + Kubernetes** 기반으로 구축하는 프로젝트이다. Apple Silicon M4 Max (128GB RAM) 위에서 Tart VM을 활용하여 dev/platform/staging/prod 4개 클러스터를 운영하며, 실제 프로덕션 환경과 동일한 수준의 인프라를 로컬에서 완전히 재현한다.

### 핵심 목표

- 8개 마이크로서비스로 이커머스 도메인 완전 구현
- Saga 패턴 기반 분산 트랜잭션 처리
- GitOps(ArgoCD) + CI/CD(GitHub Actions) 기반 자동 배포
- Prometheus/Grafana/Loki/Jaeger 기반 풀스택 옵저버빌리티
- Cilium eBPF 기반 제로 트러스트 네트워크 보안

---

## 2. 전체 아키텍처 다이어그램

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│  MacBook Pro Apple Silicon (M4 Max · 16 CPU / 128GB RAM)                       │
│                                                                                 │
│  ┌───────────────────── Tart VM Layer (Hypervisor.framework) ────────────────┐  │
│  │                                                                           │  │
│  │  ┌──────────── platform (관제) ──────────┐  ┌──────── dev (개발) ────────┐│  │
│  │  │  master   (2C/4G) - Control Plane     │  │  master  (2C/4G)          ││  │
│  │  │  worker1  (3C/12G) - Monitoring       │  │  worker1 (2C/8G)          ││  │
│  │  │  worker2  (2C/8G)  - CI/CD            │  │   → 이커머스 서비스 배포   ││  │
│  │  └───────────────────────────────────────┘  └────────────────────────────┘│  │
│  │                                                                           │  │
│  │  ┌──────── staging (검증) ───────┐  ┌──────────── prod (운영) ──────────┐ │  │
│  │  │  master  (2C/4G)              │  │  master  (2C/3G)                  │ │  │
│  │  │  worker1 (2C/8G)              │  │  worker1 (2C/8G)                  │ │  │
│  │  │   → 프리프로덕션 검증          │  │  worker2 (2C/8G)                  │ │  │
│  │  └───────────────────────────────┘  │   → 프로덕션 워크로드              │ │  │
│  │                                     └───────────────────────────────────┘ │  │
│  │  Total: 10 VMs / 21 vCPU / ~71.5 GB RAM                                  │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                                                                 │
│  ┌─────────────────── Kubernetes Layer (kubeadm v1.31) ──────────────────────┐  │
│  │                                                                           │  │
│  │  ┌── API Gateway ──┐                                                      │  │
│  │  │  NGINX Ingress   │                                                      │  │
│  │  │  + Rate Limiting │                                                      │  │
│  │  └───────┬──────────┘                                                      │  │
│  │          │                                                                 │  │
│  │  ┌──────┴──────────────────────────────────────────────────────────┐       │  │
│  │  │                 Cilium CNI (eBPF, NetworkPolicy)                  │       │  │
│  │  │                                                                  │       │  │
│  │  │  ┌──────────┐ ┌───────────┐ ┌──────────┐ ┌──────────────────┐   │       │  │
│  │  │  │  User    │ │  Product  │ │  Order   │ │    Payment       │   │       │  │
│  │  │  │  Service │ │  Service  │ │  Service │ │    Service       │   │       │  │
│  │  │  └────┬─────┘ └─────┬─────┘ └────┬─────┘ └───────┬──────────┘   │       │  │
│  │  │       │             │            │               │              │       │  │
│  │  │  ┌────┴─────┐ ┌─────┴─────┐ ┌────┴──────┐ ┌─────┴────────────┐ │       │  │
│  │  │  │ Delivery │ │  Search   │ │  Review   │ │  Notification    │ │       │  │
│  │  │  │ Service  │ │  Service  │ │  Service  │ │  Service         │ │       │  │
│  │  │  └──────────┘ └───────────┘ └───────────┘ └──────────────────┘ │       │  │
│  │  └──────────────────────────────────────────────────────────────────┘       │  │
│  │                                                                           │  │
│  │  ┌── Data Layer ──────────────────────────────────────────────────────┐   │  │
│  │  │  PostgreSQL (서비스별 DB)  │  Redis (캐시/세션)  │  RabbitMQ (이벤트)│   │  │
│  │  │  Elasticsearch (검색)                                               │   │  │
│  │  └────────────────────────────────────────────────────────────────────┘   │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
│                                                                                 │
│  ┌── Platform Services ─────────────────────────────────────────────────────┐  │
│  │  Prometheus/Grafana │ Loki/Promtail │ Jaeger │ ArgoCD │ GitHub Actions │ Harbor │  │
│  └───────────────────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────────────────┘
```

---

## 3. 마이크로서비스 설명

### 3.1 서비스 목록

| 서비스 | 포트 | 설명 | 주요 데이터 저장소 |
|--------|------|------|-------------------|
| **user-service** | 8001 | 회원 가입/로그인, 프로필 관리, 배송지 관리 | PostgreSQL (user_db), Redis (세션) |
| **product-service** | 8002 | 상품 CRUD, 카테고리 관리, 재고 관리, 가격 이력 | PostgreSQL (product_db), Redis (캐시), Elasticsearch |
| **order-service** | 8003 | 주문 생성/취소, 주문 상태 관리, Saga Orchestrator | PostgreSQL (order_db), Redis (주문 상태 캐시) |
| **payment-service** | 8004 | 결제 처리, 환불 처리, 결제 수단 관리 | PostgreSQL (payment_db) |
| **delivery-service** | 8005 | 배송 추적, 배송 상태 업데이트, 배송사 연동 | PostgreSQL (delivery_db) |
| **search-service** | 8006 | 상품 검색 (한국어 nori 분석기), 자동완성, 인기 검색어 | Elasticsearch, Redis (인기 검색어 캐시) |
| **review-service** | 8007 | 리뷰 작성/수정/삭제, 평점 집계, 리뷰 이미지 | PostgreSQL (review_db), Redis (평점 캐시) |
| **notification-service** | 8008 | 알림 발송 (이메일/SMS/푸시/카카오 알림톡), 알림 이력 관리 | PostgreSQL (notification_db), Redis (발송 큐) |

### 3.2 각 서비스 상세

#### user-service (회원 서비스)
- **역할**: 회원 가입, 로그인(JWT), 프로필 CRUD, 배송지 관리
- **핵심 기능**: 비밀번호 bcrypt 해싱, JWT 토큰 발급/갱신, OAuth2 소셜 로그인
- **이벤트 발행**: `user.created`, `user.updated`, `user.deleted`
- **의존 서비스**: 없음 (기반 서비스)

#### product-service (상품 서비스)
- **역할**: 상품 등록/수정/삭제, 카테고리 트리 관리, 재고 차감/복원
- **핵심 기능**: 재고 동시성 제어 (비관적 락), 상품 이미지 URL 관리, 카테고리 계층 구조
- **이벤트 발행**: `product.created`, `product.updated`, `product.stock_updated`, `product.price_changed`
- **이벤트 구독**: `order.created` (재고 차감), `order.cancelled` (재고 복원)

#### order-service (주문 서비스)
- **역할**: 주문 생성, 주문 상태 관리, Saga Orchestrator
- **핵심 기능**: Saga 패턴으로 분산 트랜잭션 조율, 주문 상태 머신 (PENDING -> CONFIRMED -> SHIPPED -> DELIVERED)
- **이벤트 발행**: `order.created`, `order.confirmed`, `order.cancelled`, `order.completed`
- **이벤트 구독**: `payment.completed`, `payment.failed`, `delivery.status_updated`

#### payment-service (결제 서비스)
- **역할**: 결제 요청 처리, 결제 취소/환불
- **핵심 기능**: PG사 연동 추상화, 결제 멱등성 보장 (idempotency key), 부분 환불
- **이벤트 발행**: `payment.completed`, `payment.failed`, `payment.refunded`
- **이벤트 구독**: `order.created` (결제 요청), `order.cancelled` (환불 요청)

#### delivery-service (배송 서비스)
- **역할**: 배송 생성, 배송 추적, 배송 상태 업데이트
- **핵심 기능**: 배송사 API 연동, 송장 번호 관리, 배송 상태 웹훅
- **이벤트 발행**: `delivery.created`, `delivery.status_updated`, `delivery.completed`
- **이벤트 구독**: `order.confirmed` (배송 생성), `order.cancelled` (배송 취소)

#### search-service (검색 서비스)
- **역할**: 상품 전문 검색, 자동완성, 인기 검색어
- **핵심 기능**: Elasticsearch nori 한국어 형태소 분석기, 검색어 자동완성 (completion suggester), 검색 랭킹
- **이벤트 구독**: `product.created`, `product.updated`, `product.deleted` (인덱스 동기화)

#### review-service (리뷰 서비스)
- **역할**: 리뷰 CRUD, 평점 집계, 구매 확인 후 리뷰 작성
- **핵심 기능**: 구매 인증 리뷰, 평점 실시간 집계 (Redis), 리뷰 이미지 업로드
- **이벤트 발행**: `review.created`, `review.updated`, `review.deleted`
- **이벤트 구독**: `order.completed` (리뷰 작성 가능 알림)

#### notification-service (알림 서비스)
- **역할**: 다채널 알림 발송 (이메일/SMS/푸시/카카오 알림톡), 알림 이력
- **핵심 기능**: 템플릿 기반 알림, 발송 재시도 (exponential backoff), 발송 실패 DLQ
- **이벤트 구독**: `order.created`, `order.confirmed`, `payment.completed`, `delivery.status_updated`, `review.created`

---

## 4. 기술 스택

### 4.1 서비스 계층

| 구분 | 기술 | 버전 | 용도 |
|------|------|------|------|
| 언어 | Python | 3.12 | 서비스 구현 |
| 프레임워크 | FastAPI | 0.115+ | REST API 서버 |
| ASGI 서버 | Uvicorn | 0.30+ | 비동기 HTTP 서버 |
| ORM | SQLAlchemy | 2.0+ | 데이터베이스 ORM |
| 마이그레이션 | Alembic | 1.13+ | 스키마 마이그레이션 |
| 검증 | Pydantic | 2.0+ | 요청/응답 스키마 |
| 테스트 | Pytest | 8.0+ | 단위/통합 테스트 |
| 비동기 HTTP | httpx | 0.27+ | 서비스 간 동기 통신 |
| 메시지 큐 | aio-pika | 9.0+ | RabbitMQ 비동기 클라이언트 |

### 4.2 데이터 계층

| 구분 | 기술 | 버전 | 용도 |
|------|------|------|------|
| RDBMS | PostgreSQL | 16 | 서비스별 독립 DB |
| 캐시 | Redis | 7 | 세션, 캐시, 임시 데이터 |
| 메시지 브로커 | RabbitMQ | 3.13 | 비동기 이벤트 통신 |
| 검색 엔진 | Elasticsearch | 8.x | 상품 전문 검색 |

### 4.3 인프라 계층

| 구분 | 기술 | 버전 | 용도 |
|------|------|------|------|
| 가상화 | Tart | 최신 | Apple Hypervisor.framework VM |
| OS | Ubuntu | 24.04 ARM64 | 게스트 OS |
| 컨테이너 런타임 | containerd | 1.7+ | CRI 런타임 |
| 오케스트레이션 | Kubernetes | 1.31 (kubeadm) | 컨테이너 오케스트레이션 |
| CNI | Cilium | 1.16+ | eBPF 기반 네트워킹 |
| Ingress | NGINX Ingress | 1.10+ | L7 로드밸런서 |
| LB | MetalLB | 0.14+ | 베어메탈 LB |

### 4.4 플랫폼 계층

| 구분 | 기술 | 용도 |
|------|------|------|
| 모니터링 | Prometheus + Grafana | 메트릭 수집 및 시각화 |
| 로깅 | Loki + Promtail | 로그 집계 |
| 트레이싱 | Jaeger | 분산 트레이싱 |
| CI | GitHub Actions | 빌드/테스트 파이프라인 |
| CD | ArgoCD | GitOps 배포 |
| 레지스트리 | Harbor | 컨테이너 이미지 저장소 |
| 시크릿 | Sealed Secrets | 암호화된 시크릿 관리 |

---

## 5. 서비스 간 통신 방식

### 5.1 동기 통신 (Synchronous - REST)

서비스 간 즉시 응답이 필요한 경우 REST API를 사용한다.

```
┌──────────┐  GET /api/v1/products/{id}  ┌───────────┐
│  Order   │ ──────────────────────────→ │  Product  │
│  Service │ ←────────────────────────── │  Service  │
└──────────┘    200 OK + product data     └───────────┘

┌──────────┐  GET /api/v1/users/{id}     ┌───────────┐
│  Order   │ ──────────────────────────→ │   User    │
│  Service │ ←────────────────────────── │  Service  │
└──────────┘    200 OK + user data        └───────────┘
```

**동기 통신이 사용되는 경우:**
- 주문 생성 시 상품 정보/가격 조회 (order -> product)
- 주문 생성 시 사용자 정보/배송지 조회 (order -> user)
- 리뷰 작성 시 주문 완료 여부 확인 (review -> order)
- 검색 결과에 상품 상세 정보 보강 (search -> product)

**서비스 디스커버리:**
- Kubernetes Service DNS 활용: `http://{service-name}.{namespace}.svc.cluster.local:{port}`
- 예: `http://product-service.ecommerce.svc.cluster.local:8002`

### 5.2 비동기 통신 (Asynchronous - RabbitMQ)

이벤트 기반 느슨한 결합이 필요한 경우 RabbitMQ를 사용한다.

```
┌──────────┐                    ┌──────────────┐                    ┌───────────┐
│  Order   │  order.created    │              │  order.created    │  Payment  │
│  Service │ ────────────────→ │   RabbitMQ   │ ────────────────→ │  Service  │
└──────────┘                    │              │                    └───────────┘
                                │   Exchange   │  order.created    ┌───────────┐
                                │   (topic)    │ ────────────────→ │  Product  │
                                │              │                    │ (재고차감) │
                                │              │  order.created    └───────────┘
                                │              │ ────────────────→ ┌─────────────┐
                                └──────────────┘                   │Notification │
                                                                   │  (알림발송)  │
                                                                   └─────────────┘
```

**RabbitMQ Exchange/Queue 구조:**

| Exchange | Type | Routing Key 패턴 | 구독 Queue |
|----------|------|------------------|-----------|
| `ecommerce.events` | topic | `order.*` | payment.events, inventory.updates, notification.events, delivery.events |
| `ecommerce.events` | topic | `payment.*` | order.events, notification.events |
| `ecommerce.events` | topic | `delivery.*` | order.events, notification.events |
| `ecommerce.events` | topic | `product.*` | search.index, notification.events |
| `ecommerce.events` | topic | `user.*` | notification.events |
| `ecommerce.dlx` | fanout | `dlx.*` | 큐별 개별 DLQ (예: order.events.dlq, payment.events.dlq 등) |

### 5.3 통신 방식 선택 기준

| 기준 | 동기 (REST) | 비동기 (RabbitMQ) |
|------|-------------|-------------------|
| 응답 필요 | 즉시 응답 필요 | 응답 불필요 / 지연 허용 |
| 결합도 | 높음 (호출 서비스 의존) | 낮음 (이벤트 기반) |
| 실패 처리 | Circuit Breaker, Retry | DLQ, 재처리 |
| 사용 사례 | 데이터 조회, 유효성 검증 | 상태 변경 전파, 알림 |

---

## 6. 주문 Saga 패턴

### 6.1 Saga 개요

분산 마이크로서비스 환경에서 단일 트랜잭션이 불가능하므로, **Orchestration Saga 패턴**을 사용하여 주문 프로세스의 일관성을 보장한다. `order-service`가 Saga Orchestrator 역할을 담당한다.

### 6.2 정상 주문 흐름 (Happy Path)

```
Client                Order              Product           Payment           Delivery         Notification
  │                    │                    │                 │                  │                  │
  │  POST /orders      │                    │                 │                  │                  │
  │───────────────────→│                    │                 │                  │                  │
  │                    │                    │                 │                  │                  │
  │                    │ 1. 주문 생성        │                 │                  │                  │
  │                    │ (status=PENDING)    │                 │                  │                  │
  │                    │                    │                 │                  │                  │
  │                    │ order.created      │                 │                  │                  │
  │                    │───────────────────→│                 │                  │                  │
  │                    │                    │ 2. 재고 차감     │                  │                  │
  │                    │                    │ stock.reserved  │                  │                  │
  │                    │←───────────────────│                 │                  │                  │
  │                    │                    │                 │                  │                  │
  │                    │ payment.request    │                 │                  │                  │
  │                    │────────────────────────────────────→│                  │                  │
  │                    │                    │                 │ 3. 결제 처리      │                  │
  │                    │                    │                 │ payment.completed│                  │
  │                    │←────────────────────────────────────│                  │                  │
  │                    │                    │                 │                  │                  │
  │                    │ 4. 주문 확정        │                 │                  │                  │
  │                    │ (status=CONFIRMED)  │                 │                  │                  │
  │                    │                    │                 │                  │                  │
  │                    │ order.confirmed    │                 │                  │                  │
  │                    │─────────────────────────────────────────────────────→│                  │
  │                    │                    │                 │                  │ 5. 배송 생성      │
  │                    │                    │                 │                  │                  │
  │                    │ order.confirmed    │                 │                  │                  │
  │                    │──────────────────────────────────────────────────────────────────────→│
  │                    │                    │                 │                  │                  │
  │  201 Created       │                    │                 │                  │  6. 알림 발송     │
  │←───────────────────│                    │                 │                  │                  │
```

### 6.3 보상 트랜잭션 (Compensation)

결제 실패 시 보상 트랜잭션이 역순으로 실행된다.

```
Order Service (Saga Orchestrator)
  │
  ├─ Step 1: 재고 차감 요청 ──→ Product Service ──→ 성공
  │
  ├─ Step 2: 결제 요청 ──→ Payment Service ──→ 실패!
  │
  │  ◀━━━━━━━━ 보상 트랜잭션 시작 ━━━━━━━━━
  │
  ├─ Compensate 1: 재고 복원 요청 ──→ Product Service ──→ stock.restored
  │
  └─ 주문 상태 변경: PENDING → CANCELLED
     └─ 알림 발송: "주문이 취소되었습니다"
```

**Saga 상태 머신:**

```
                    ┌──────────┐
                    │ PENDING  │
                    └────┬─────┘
                         │
                 ┌───────┴───────┐
                 │               │
            결제 성공         결제 실패
                 │               │
          ┌──────┴──────┐  ┌─────┴──────┐
          │  CONFIRMED  │  │ CANCELLED  │
          └──────┬──────┘  └────────────┘
                 │
          ┌──────┴──────┐
          │  SHIPPED    │
          └──────┬──────┘
                 │
          ┌──────┴──────┐
          │  DELIVERED  │
          └──────┬──────┘
                 │
          ┌──────┴──────┐
          │  COMPLETED  │
          └─────────────┘
```

### 6.4 멱등성 보장

모든 Saga 단계는 멱등성을 보장한다:
- **주문**: `order_id`를 idempotency key로 사용
- **결제**: `payment_idempotency_key` 필드로 중복 결제 방지
- **재고**: `reservation_id`로 중복 차감 방지
- **배송**: `order_id` 기반 중복 배송 생성 방지

---

## 7. VM / 클러스터 배치도

### 7.1 클러스터별 네트워크 설정

| 클러스터 | Pod CIDR | Service CIDR | 노드 수 | 총 리소스 |
|----------|----------|--------------|---------|----------|
| platform | `10.10.0.0/16` | `10.96.0.0/16` | 3 (1M + 2W) | 7 vCPU / 24 GB |
| dev | `10.20.0.0/16` | `10.97.0.0/16` | 2 (1M + 1W) | 4 vCPU / 12 GB |
| staging | `10.30.0.0/16` | `10.98.0.0/16` | 2 (1M + 1W) | 4 vCPU / 12 GB |
| prod | `10.40.0.0/16` | `10.99.0.0/16` | 3 (1M + 2W) | 6 vCPU / 19 GB |

### 7.2 서비스 배치 전략

```
┌─────────────── platform 클러스터 ──────────────────┐
│                                                     │
│  platform-worker1 (3C/12G):                        │
│    ├── Prometheus (메트릭 수집/저장)                  │
│    ├── Grafana (시각화)                              │
│    ├── Loki (로그 수집)                              │
│    ├── Promtail (로그 전송)                           │
│    └── AlertManager (알림)                           │
│                                                     │
│  platform-worker2 (2C/8G):                          │
│    ├── GitHub Actions (CI 파이프라인)                   │
│    ├── ArgoCD (GitOps CD)                           │
│    └── Harbor (컨테이너 레지스트리)                    │
└─────────────────────────────────────────────────────┘

┌─────────────── dev 클러스터 ────────────────────────┐
│                                                     │
│  dev-worker1 (2C/8G):                              │
│    ├── user-service        (이커머스 서비스)           │
│    ├── product-service                               │
│    ├── order-service                                 │
│    ├── payment-service                               │
│    ├── delivery-service                              │
│    ├── search-service                                │
│    ├── review-service                                │
│    ├── notification-service                          │
│    ├── PostgreSQL (서비스별 DB)                       │
│    ├── Redis (캐시/세션)                              │
│    ├── RabbitMQ (메시지 브로커)                       │
│    ├── Elasticsearch (검색 엔진)                      │
│    └── Cilium NetworkPolicy (L3/L4/L7)              │
└─────────────────────────────────────────────────────┘

┌─────────────── staging 클러스터 ────────────────────┐
│  staging-worker1: dev와 동일 구성 (프리프로덕션 검증) │
└─────────────────────────────────────────────────────┘

┌─────────────── prod 클러스터 ───────────────────────┐
│  prod-worker1 + prod-worker2:                       │
│    → 서비스 이중화 배포 (Anti-affinity)               │
│    → HPA 기반 오토스케일링                            │
│    → PDB 기반 최소 가용성 보장                         │
└─────────────────────────────────────────────────────┘
```

### 7.3 Namespace 구조

| Namespace | 클러스터 | 용도 |
|-----------|---------|------|
| `ecommerce` | dev, staging, prod | 이커머스 마이크로서비스 |
| `ecommerce-data` | dev, staging, prod | PostgreSQL, Redis, RabbitMQ, Elasticsearch |
| `monitoring` | platform | Prometheus, Grafana, AlertManager |
| `logging` | platform | Loki, Promtail |
| `tracing` | platform | Jaeger |
| `cicd` | platform | GitHub Actions, ArgoCD |
| `registry` | platform | Harbor |
| `ingress-nginx` | dev, staging, prod | NGINX Ingress Controller |
| `metallb-system` | dev, staging, prod | MetalLB |
| `kube-system` | 전체 | Cilium, CoreDNS, metrics-server |

---

## 8. 프로젝트 디렉토리 구조

```
service_infra/
├── docs/                          ← 프로젝트 문서
│   ├── 00-overview.md             ← 전체 개요 (현재 문서)
│   ├── 01-infrastructure.md       ← 인프라 구축
│   ├── 02-data-layer.md           ← 데이터 계층
│   ├── 03-services.md             ← 서비스 개발
│   ├── 04-deployment.md           ← 배포 전략
│   ├── 05-monitoring.md           ← 모니터링
│   ├── 06-security.md             ← 보안
│   ├── 07-troubleshooting.md      ← 트러블슈팅
│   └── issues/                    ← 이슈 로그
│       └── ISSUE-LOG.md
│
├── services/                      ← 마이크로서비스 소스코드
│   ├── api-gateway/               ← API 게이트웨이
│   ├── user-service/              ← 회원 서비스
│   ├── product-service/           ← 상품 서비스
│   ├── order-service/             ← 주문 서비스
│   ├── payment-service/           ← 결제 서비스
│   ├── delivery-service/          ← 배송 서비스
│   ├── search-service/            ← 검색 서비스
│   ├── review-service/            ← 리뷰 서비스
│   └── notification-service/      ← 알림 서비스
│
├── data/                          ← 데이터 계층 설정
│   ├── postgresql/                ← PostgreSQL 설정/스키마
│   ├── redis/                     ← Redis 설정
│   ├── rabbitmq/                  ← RabbitMQ 설정
│   └── elasticsearch/             ← Elasticsearch 설정/매핑
│
├── infrastructure/                ← 인프라 설정
│   ├── k8s/                       ← Kubernetes 매니페스트
│   │   ├── ingress/               ← Ingress 규칙
│   │   ├── network-policies/      ← NetworkPolicy
│   │   ├── pod-security/          ← Pod Security Standards
│   │   └── rbac/                  ← RBAC 설정
│   └── scripts/                   ← 인프라 자동화 스크립트
│
├── helm/                          ← Helm 차트
│   └── ecommerce-service/         ← 공통 서비스 Helm 차트
│       └── templates/             ← 차트 템플릿
│
├── environments/                  ← 환경별 설정
│   ├── dev/                       ← 개발 환경 values
│   ├── staging/                   ← 스테이징 환경 values
│   └── prod/                      ← 프로덕션 환경 values
│
├── platform/                      ← 플랫폼 서비스 설정
│   ├── argocd/                    ← ArgoCD 설정
│   ├── harbor/                    ← Harbor 설정
│   ├── logging/                   ← Loki/Promtail 설정
│   │   ├── loki/
│   │   └── promtail/
│   ├── monitoring/                ← Prometheus/Grafana 설정
│   │   ├── alertmanager/
│   │   ├── grafana/
│   │   └── prometheus/
│   └── tracing/                   ← Jaeger 설정
│
└── README.md
```
