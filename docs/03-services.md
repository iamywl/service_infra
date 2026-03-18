# 03. 마이크로서비스 개발 가이드

## 1. FastAPI 서비스 공통 구조

### 1.1 서비스 디렉토리 구조

모든 서비스는 동일한 디렉토리 구조를 따른다.

```
services/{service-name}/
├── src/
│   ├── __init__.py
│   ├── main.py                 ← FastAPI 앱 진입점
│   ├── config.py               ← 환경 설정 (Pydantic Settings)
│   ├── api/
│   │   ├── __init__.py
│   │   └── v1/
│   │       ├── __init__.py
│   │       └── router.py       ← API 라우터 (endpoints)
│   ├── models/
│   │   ├── __init__.py
│   │   └── {entity}.py         ← SQLAlchemy ORM 모델
│   ├── schemas/
│   │   ├── __init__.py
│   │   └── {entity}.py         ← Pydantic 스키마 (요청/응답)
│   ├── repositories/
│   │   ├── __init__.py
│   │   └── {entity}.py         ← DB 접근 계층 (Repository 패턴)
│   ├── services/
│   │   ├── __init__.py
│   │   └── {entity}.py         ← 비즈니스 로직 계층
│   ├── events/
│   │   ├── __init__.py
│   │   ├── publisher.py        ← RabbitMQ 이벤트 발행
│   │   └── consumer.py         ← RabbitMQ 이벤트 구독
│   └── middleware/
│       ├── __init__.py
│       ├── logging.py          ← 구조화 로깅 미들웨어
│       ├── tracing.py          ← Jaeger 트레이싱 미들웨어
│       └── error_handler.py    ← 글로벌 예외 처리
├── tests/
│   ├── __init__.py
│   ├── conftest.py             ← Pytest fixtures
│   ├── test_api/               ← API 통합 테스트
│   ├── test_services/          ← 서비스 계층 단위 테스트
│   └── test_repositories/      ← 리포지토리 계층 테스트
├── helm/
│   ├── Chart.yaml
│   ├── values.yaml
│   └── templates/
│       ├── deployment.yaml
│       ├── service.yaml
│       ├── configmap.yaml
│       └── hpa.yaml
├── Dockerfile
├── requirements.txt
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
└── pyproject.toml
```

### 1.2 공통 main.py 패턴

```python
# services/{service-name}/src/main.py
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from src.config import settings
from src.api.v1.router import router as v1_router
from src.middleware.logging import LoggingMiddleware
from src.middleware.error_handler import setup_exception_handlers
from src.events.consumer import start_consumer, stop_consumer
from src.models import init_db

@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작/종료 시 실행되는 라이프사이클 관리"""
    # Startup
    await init_db()
    await start_consumer()
    yield
    # Shutdown
    await stop_consumer()

app = FastAPI(
    title=settings.SERVICE_NAME,
    version=settings.VERSION,
    docs_url="/docs",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# 미들웨어
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(LoggingMiddleware)

# 예외 핸들러
setup_exception_handlers(app)

# 라우터
app.include_router(v1_router, prefix="/api/v1")

# 헬스체크
@app.get("/health")
async def health_check():
    return {"status": "healthy", "service": settings.SERVICE_NAME}

@app.get("/ready")
async def readiness_check():
    """DB, Redis, RabbitMQ 연결 상태 확인"""
    checks = {}
    # DB 연결 확인
    try:
        from src.models import get_db_session
        async with get_db_session() as session:
            await session.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception as e:
        checks["database"] = str(e)

    all_ok = all(v == "ok" for v in checks.values())
    return {"status": "ready" if all_ok else "not_ready", "checks": checks}
```

### 1.3 공통 config.py 패턴

```python
# services/{service-name}/src/config.py
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    # 서비스 기본 설정
    SERVICE_NAME: str = "user-service"
    VERSION: str = "1.0.0"
    HOST: str = "0.0.0.0"
    PORT: int = 8001
    DEBUG: bool = False

    # PostgreSQL
    DATABASE_URL: str = "postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/user_db"
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 10

    # Redis
    REDIS_URL: str = "redis://:changeme-redis@redis-master.ecommerce-data.svc.cluster.local:6379/0"

    # RabbitMQ
    RABBITMQ_URL: str = "amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq.ecommerce-data.svc.cluster.local:5672/"

    # 서비스 디스커버리 (다른 서비스 URL)
    USER_SERVICE_URL: str = "http://user-service.ecommerce.svc.cluster.local:8001"
    PRODUCT_SERVICE_URL: str = "http://product-service.ecommerce.svc.cluster.local:8002"
    ORDER_SERVICE_URL: str = "http://order-service.ecommerce.svc.cluster.local:8003"
    PAYMENT_SERVICE_URL: str = "http://payment-service.ecommerce.svc.cluster.local:8004"

    # JWT
    JWT_SECRET_KEY: str = "changeme-jwt-secret"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_MINUTES: int = 60

    # Jaeger 트레이싱
    JAEGER_AGENT_HOST: str = "jaeger-agent.tracing.svc.cluster.local"
    JAEGER_AGENT_PORT: int = 6831

    # 로깅
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "json"

    class Config:
        env_file = ".env"
        env_prefix = ""

settings = Settings()
```

### 1.4 공통 이벤트 발행 패턴

```python
# services/{service-name}/src/events/publisher.py
import json
import aio_pika
from src.config import settings

class EventPublisher:
    def __init__(self):
        self.connection = None
        self.channel = None

    async def connect(self):
        self.connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
        self.channel = await self.connection.channel()
        self.exchange = await self.channel.declare_exchange(
            "ecommerce.events",
            aio_pika.ExchangeType.TOPIC,
            durable=True,
        )

    async def publish(self, routing_key: str, payload: dict):
        """이벤트 발행

        Args:
            routing_key: 예) "order.created", "payment.completed"
            payload: 이벤트 데이터 딕셔너리
        """
        if not self.channel:
            await self.connect()

        message = aio_pika.Message(
            body=json.dumps(payload, default=str).encode(),
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            headers={
                "service": settings.SERVICE_NAME,
                "event_type": routing_key,
            },
        )

        await self.exchange.publish(message, routing_key=routing_key)

    async def close(self):
        if self.connection:
            await self.connection.close()

publisher = EventPublisher()
```

### 1.5 공통 이벤트 구독 패턴

```python
# services/{service-name}/src/events/consumer.py
import json
import logging
import aio_pika
from src.config import settings

logger = logging.getLogger(__name__)

class EventConsumer:
    def __init__(self):
        self.connection = None
        self.channel = None
        self.handlers = {}

    def register_handler(self, routing_key: str, handler):
        """이벤트 핸들러 등록"""
        self.handlers[routing_key] = handler

    async def connect(self, queue_name: str):
        self.connection = await aio_pika.connect_robust(settings.RABBITMQ_URL)
        self.channel = await self.connection.channel()
        await self.channel.set_qos(prefetch_count=10)

        self.queue = await self.channel.declare_queue(
            queue_name,
            durable=True,
            arguments={
                "x-dead-letter-exchange": "ecommerce.dlx",
                "x-dead-letter-routing-key": f"dlx.{queue_name.replace('_queue', '')}",
            },
        )

    async def start(self):
        async with self.queue.iterator() as queue_iter:
            async for message in queue_iter:
                async with message.process():
                    try:
                        routing_key = message.routing_key
                        body = json.loads(message.body.decode())
                        logger.info(f"Received event: {routing_key}")

                        handler = self.handlers.get(routing_key)
                        if handler:
                            await handler(body)
                        else:
                            logger.warning(f"No handler for: {routing_key}")
                    except Exception as e:
                        logger.error(f"Failed to process message: {e}")
                        # nack -> DLQ로 이동
                        await message.reject(requeue=False)

    async def close(self):
        if self.connection:
            await self.connection.close()

consumer = EventConsumer()

async def start_consumer():
    # 서비스별로 구현
    pass

async def stop_consumer():
    await consumer.close()
```

---

## 2. 각 서비스별 API 명세

### 2.1 user-service (포트: 8001)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| POST | `/api/v1/users/register` | 회원 가입 | - |
| POST | `/api/v1/users/login` | 로그인 (JWT 발급) | - |
| POST | `/api/v1/users/refresh` | 토큰 갱신 | JWT |
| GET | `/api/v1/users/me` | 내 정보 조회 | JWT |
| PUT | `/api/v1/users/me` | 내 정보 수정 | JWT |
| DELETE | `/api/v1/users/me` | 회원 탈퇴 | JWT |
| GET | `/api/v1/users/{user_id}` | 사용자 정보 조회 (내부용) | ServiceAuth |
| GET | `/api/v1/users/me/addresses` | 배송지 목록 조회 | JWT |
| POST | `/api/v1/users/me/addresses` | 배송지 추가 | JWT |
| PUT | `/api/v1/users/me/addresses/{id}` | 배송지 수정 | JWT |
| DELETE | `/api/v1/users/me/addresses/{id}` | 배송지 삭제 | JWT |

### 2.2 product-service (포트: 8002)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| GET | `/api/v1/products` | 상품 목록 (페이지네이션, 필터) | - |
| GET | `/api/v1/products/{id}` | 상품 상세 조회 | - |
| POST | `/api/v1/products` | 상품 등록 | JWT (판매자) |
| PUT | `/api/v1/products/{id}` | 상품 수정 | JWT (판매자) |
| DELETE | `/api/v1/products/{id}` | 상품 삭제 | JWT (판매자) |
| GET | `/api/v1/products/{id}/stock` | 재고 조회 | - |
| PUT | `/api/v1/products/{id}/stock` | 재고 수정 (내부용) | ServiceAuth |
| POST | `/api/v1/products/{id}/stock/reserve` | 재고 차감 (내부용) | ServiceAuth |
| POST | `/api/v1/products/{id}/stock/restore` | 재고 복원 (내부용) | ServiceAuth |
| GET | `/api/v1/categories` | 카테고리 트리 조회 | - |
| POST | `/api/v1/categories` | 카테고리 생성 | JWT (관리자) |
| GET | `/api/v1/products/{id}/price-history` | 가격 이력 조회 | - |

### 2.3 order-service (포트: 8003)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| POST | `/api/v1/orders` | 주문 생성 | JWT |
| GET | `/api/v1/orders` | 내 주문 목록 | JWT |
| GET | `/api/v1/orders/{id}` | 주문 상세 조회 | JWT |
| POST | `/api/v1/orders/{id}/cancel` | 주문 취소 | JWT |
| GET | `/api/v1/orders/{id}/status` | 주문 상태 조회 | JWT |
| GET | `/api/v1/orders/{id}/saga` | Saga 상태 조회 (내부용) | ServiceAuth |

### 2.4 payment-service (포트: 8004)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| POST | `/api/v1/payments` | 결제 요청 (내부용) | ServiceAuth |
| GET | `/api/v1/payments/{id}` | 결제 상세 조회 | JWT |
| GET | `/api/v1/payments/order/{order_id}` | 주문별 결제 조회 | JWT |
| POST | `/api/v1/payments/{id}/refund` | 환불 요청 | JWT |
| GET | `/api/v1/payments/{id}/refunds` | 환불 이력 조회 | JWT |

### 2.5 delivery-service (포트: 8005)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| POST | `/api/v1/deliveries` | 배송 생성 (내부용) | ServiceAuth |
| GET | `/api/v1/deliveries/{id}` | 배송 상세 조회 | JWT |
| GET | `/api/v1/deliveries/order/{order_id}` | 주문별 배송 조회 | JWT |
| GET | `/api/v1/deliveries/{id}/tracking` | 배송 추적 이력 | JWT |
| PUT | `/api/v1/deliveries/{id}/status` | 배송 상태 업데이트 (내부/웹훅) | ServiceAuth |

### 2.6 search-service (포트: 8006)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| GET | `/api/v1/search` | 상품 검색 (쿼리, 필터, 정렬) | - |
| GET | `/api/v1/search/autocomplete` | 자동완성 | - |
| GET | `/api/v1/search/popular` | 인기 검색어 | - |
| POST | `/api/v1/search/index` | 상품 인덱싱 (내부용) | ServiceAuth |
| DELETE | `/api/v1/search/index/{product_id}` | 인덱스 삭제 (내부용) | ServiceAuth |

### 2.7 review-service (포트: 8007)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| GET | `/api/v1/reviews/product/{product_id}` | 상품 리뷰 목록 | - |
| POST | `/api/v1/reviews` | 리뷰 작성 | JWT |
| PUT | `/api/v1/reviews/{id}` | 리뷰 수정 | JWT |
| DELETE | `/api/v1/reviews/{id}` | 리뷰 삭제 | JWT |
| GET | `/api/v1/reviews/product/{product_id}/summary` | 평점 요약 | - |
| POST | `/api/v1/reviews/{id}/helpful` | 도움이 됐어요 | JWT |
| GET | `/api/v1/reviews/me` | 내가 쓴 리뷰 | JWT |

### 2.8 notification-service (포트: 8008)

| 메서드 | 경로 | 설명 | 인증 |
|--------|------|------|------|
| GET | `/api/v1/notifications` | 내 알림 목록 | JWT |
| GET | `/api/v1/notifications/unread-count` | 읽지 않은 알림 수 | JWT |
| PUT | `/api/v1/notifications/{id}/read` | 알림 읽음 처리 | JWT |
| PUT | `/api/v1/notifications/read-all` | 전체 읽음 처리 | JWT |
| GET | `/api/v1/notifications/settings` | 알림 설정 조회 | JWT |
| PUT | `/api/v1/notifications/settings` | 알림 설정 변경 | JWT |

---

## 3. 이벤트 발행/구독 명세

### 3.1 이벤트 목록

| 발행 서비스 | 이벤트 | Routing Key | 페이로드 핵심 필드 |
|------------|--------|-------------|-------------------|
| user-service | 회원가입 | `user.created` | `{user_id, email, name}` |
| user-service | 정보수정 | `user.updated` | `{user_id, changed_fields}` |
| user-service | 회원탈퇴 | `user.deleted` | `{user_id}` |
| product-service | 상품등록 | `product.created` | `{product_id, name, price, category}` |
| product-service | 상품수정 | `product.updated` | `{product_id, changed_fields}` |
| product-service | 재고변경 | `product.stock_updated` | `{product_id, old_qty, new_qty}` |
| product-service | 가격변경 | `product.price_changed` | `{product_id, old_price, new_price}` |
| order-service | 주문생성 | `order.created` | `{order_id, user_id, items, total}` |
| order-service | 주문확정 | `order.confirmed` | `{order_id, user_id}` |
| order-service | 주문취소 | `order.cancelled` | `{order_id, user_id, reason}` |
| order-service | 주문완료 | `order.completed` | `{order_id, user_id, items}` |
| payment-service | 결제완료 | `payment.completed` | `{payment_id, order_id, amount}` |
| payment-service | 결제실패 | `payment.failed` | `{payment_id, order_id, reason}` |
| payment-service | 환불완료 | `payment.refunded` | `{payment_id, order_id, refund_amount}` |
| delivery-service | 배송생성 | `delivery.created` | `{delivery_id, order_id, carrier}` |
| delivery-service | 상태변경 | `delivery.status_updated` | `{delivery_id, order_id, status}` |
| delivery-service | 배송완료 | `delivery.completed` | `{delivery_id, order_id}` |
| review-service | 리뷰작성 | `review.created` | `{review_id, product_id, rating}` |
| review-service | 리뷰수정 | `review.updated` | `{review_id, product_id, old_rating, new_rating}` |
| review-service | 리뷰삭제 | `review.deleted` | `{review_id, product_id}` |

### 3.2 구독 매트릭스

| 구독 서비스 | 구독 이벤트 | 처리 내용 |
|------------|------------|----------|
| payment-service | `order.created` | 결제 처리 시작 |
| payment-service | `order.cancelled` | 환불 처리 |
| product-service | `order.created` | 재고 차감 |
| product-service | `order.cancelled` | 재고 복원 |
| product-service | `review.created` | 평점 업데이트 |
| product-service | `review.updated` | 평점 재계산 |
| product-service | `review.deleted` | 평점 재계산 |
| order-service | `payment.completed` | 주문 확정 |
| order-service | `payment.failed` | 주문 취소 + 보상 트랜잭션 |
| order-service | `delivery.status_updated` | 주문 상태 업데이트 |
| delivery-service | `order.confirmed` | 배송 생성 |
| delivery-service | `order.cancelled` | 배송 취소 |
| search-service | `product.created` | 검색 인덱스 추가 |
| search-service | `product.updated` | 검색 인덱스 업데이트 |
| search-service | `product.deleted` | 검색 인덱스 삭제 |
| review-service | `order.completed` | 리뷰 작성 가능 알림 트리거 |
| notification-service | `order.*` | 주문 관련 알림 |
| notification-service | `payment.*` | 결제 관련 알림 |
| notification-service | `delivery.*` | 배송 관련 알림 |
| notification-service | `user.*` | 회원 관련 알림 |
| notification-service | `review.created` | 리뷰 등록 감사 알림 |

---

## 4. 서비스 간 의존 관계

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        서비스 의존 관계도                                  │
│                                                                         │
│  ┌──── 동기 호출 (REST) ────┐     ┌──── 비동기 이벤트 (RabbitMQ) ────┐   │
│  │  ────────→  직접 호출     │     │  - - - - →  이벤트 구독          │   │
│  └──────────────────────────┘     └───────────────────────────────────┘   │
│                                                                         │
│                                                                         │
│              ┌──────────────┐                                           │
│              │    User      │◀─ ─ ─ notification (user.*)               │
│              │   Service    │                                           │
│              └──────┬───────┘                                           │
│                     │ (REST: 사용자 정보 조회)                             │
│                     ▼                                                   │
│              ┌──────────────┐                                           │
│              │   Product    │◀─ ─ ─ search (product.*)                  │
│              │   Service    │◀─ ─ ─ order (재고 차감/복원)                │
│              └──────┬───────┘◀─ ─ ─ review (평점 업데이트)               │
│                     │ (REST: 상품/재고 조회)                              │
│                     ▼                                                   │
│              ┌──────────────┐                                           │
│              │    Order     │──────────→ Product (재고 확인, REST)        │
│              │   Service    │──────────→ User (사용자 확인, REST)         │
│              │ (Saga Orch.) │◀─ ─ ─ payment (결제 결과)                  │
│              └──────┬───────┘◀─ ─ ─ delivery (배송 상태)                 │
│                     │                                                   │
│          ┌──────────┼──────────┐                                        │
│          ▼          ▼          ▼                                        │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐                                │
│  │ Payment  │ │ Delivery │ │  Review  │──────→ Order (구매확인, REST)    │
│  │ Service  │ │ Service  │ │ Service  │                                 │
│  └──────────┘ └──────────┘ └──────────┘                                │
│                                                                         │
│              ┌──────────────┐         ┌────────────────┐                │
│              │   Search     │         │  Notification  │                │
│              │   Service    │         │    Service      │                │
│              │  (ES 인덱서)  │         │  (모든 이벤트)   │                │
│              └──────────────┘         └────────────────┘                │
│                                                                         │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 5. Docker 이미지 빌드

### 5.1 공통 Dockerfile

```dockerfile
# services/{service-name}/Dockerfile
FROM python:3.12-slim AS base

# 시스템 패키지 설치
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# 작업 디렉토리
WORKDIR /app

# Python 의존성 설치 (캐시 활용을 위해 먼저 복사)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 소스 코드 복사
COPY src/ ./src/
COPY alembic.ini .
COPY alembic/ ./alembic/

# 비루트 사용자로 실행
RUN adduser --disabled-password --gecos '' appuser
USER appuser

# 포트 노출
EXPOSE 8001

# 헬스체크
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8001/health || exit 1

# 실행
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "2"]
```

### 5.2 requirements.txt 예시

```text
# FastAPI
fastapi==0.115.6
uvicorn[standard]==0.32.1
pydantic==2.10.3
pydantic-settings==2.7.0

# 데이터베이스
sqlalchemy[asyncio]==2.0.36
asyncpg==0.30.0
alembic==1.14.0

# Redis
redis[hiredis]==5.2.1

# RabbitMQ
aio-pika==9.5.0

# HTTP 클라이언트
httpx==0.28.1

# 보안
python-jose[cryptography]==3.3.0
passlib[bcrypt]==1.7.4
python-multipart==0.0.18

# 트레이싱
opentelemetry-api==1.29.0
opentelemetry-sdk==1.29.0
opentelemetry-instrumentation-fastapi==0.50b0
opentelemetry-exporter-jaeger==1.21.0

# 유틸리티
structlog==24.4.0
tenacity==9.0.0
```

### 5.3 이미지 빌드 및 푸시

```bash
# 서비스 이미지 빌드
cd /Users/ywlee/sideproejct/service_infra

# 개별 서비스 빌드
docker build -t harbor.ecommerce.local:30443/ecommerce/user-service:1.0.0 \
  -f services/user-service/Dockerfile services/user-service/

# 전체 서비스 일괄 빌드
for svc in user product order payment delivery search review notification; do
  echo "Building ${svc}-service..."
  docker build -t harbor.ecommerce.local:30443/ecommerce/${svc}-service:1.0.0 \
    -f services/${svc}-service/Dockerfile services/${svc}-service/
done

# Harbor에 푸시
for svc in user product order payment delivery search review notification; do
  docker push harbor.ecommerce.local:30443/ecommerce/${svc}-service:1.0.0
done
```

### 5.4 멀티 아키텍처 빌드 (ARM64)

```bash
# Docker Buildx 사용 (Apple Silicon ARM64 네이티브)
docker buildx create --name multiarch --use

for svc in user product order payment delivery search review notification; do
  docker buildx build \
    --platform linux/arm64 \
    -t harbor.ecommerce.local:30443/ecommerce/${svc}-service:1.0.0 \
    -f services/${svc}-service/Dockerfile \
    services/${svc}-service/ \
    --push
done
```

---

## 6. 로컬 개발 환경 설정

### 6.1 docker-compose.yml (로컬 개발용)

```yaml
# docker-compose.yml (프로젝트 루트)
version: '3.8'

services:
  # === 데이터 계층 ===
  postgresql:
    image: postgres:16-alpine
    environment:
      POSTGRES_PASSWORD: changeme-postgres
      POSTGRES_DB: ecommerce
    ports:
      - "5432:5432"
    volumes:
      - postgres-data:/var/lib/postgresql/data
      - ./data/postgresql/init-databases.sql:/docker-entrypoint-initdb.d/init.sql

  redis:
    image: redis:7-alpine
    command: redis-server --requirepass changeme-redis
    ports:
      - "6379:6379"

  rabbitmq:
    image: rabbitmq:3-management-alpine
    environment:
      RABBITMQ_DEFAULT_USER: ecommerce_admin
      RABBITMQ_DEFAULT_PASS: changeme-rabbitmq
    ports:
      - "5672:5672"
      - "15672:15672"

  elasticsearch:
    image: docker.elastic.co/elasticsearch/elasticsearch:8.15.3
    environment:
      - discovery.type=single-node
      - xpack.security.enabled=false
      - ES_JAVA_OPTS=-Xms512m -Xmx512m
    ports:
      - "9200:9200"

  # === 마이크로서비스 ===
  user-service:
    build:
      context: ./services/user-service
    ports:
      - "8001:8001"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/user_db
      - REDIS_URL=redis://:changeme-redis@redis:6379/0
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - redis
      - rabbitmq

  product-service:
    build:
      context: ./services/product-service
    ports:
      - "8002:8002"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/product_db
      - REDIS_URL=redis://:changeme-redis@redis:6379/2
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
      - ELASTICSEARCH_URL=http://elasticsearch:9200
    depends_on:
      - postgresql
      - redis
      - rabbitmq
      - elasticsearch

  order-service:
    build:
      context: ./services/order-service
    ports:
      - "8003:8003"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/order_db
      - REDIS_URL=redis://:changeme-redis@redis:6379/4
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - redis
      - rabbitmq

  payment-service:
    build:
      context: ./services/payment-service
    ports:
      - "8004:8004"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/payment_db
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - rabbitmq

  delivery-service:
    build:
      context: ./services/delivery-service
    ports:
      - "8005:8005"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/delivery_db
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - rabbitmq

  search-service:
    build:
      context: ./services/search-service
    ports:
      - "8006:8006"
    environment:
      - ELASTICSEARCH_URL=http://elasticsearch:9200
      - REDIS_URL=redis://:changeme-redis@redis:6379/5
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - elasticsearch
      - redis
      - rabbitmq

  review-service:
    build:
      context: ./services/review-service
    ports:
      - "8007:8007"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/review_db
      - REDIS_URL=redis://:changeme-redis@redis:6379/6
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - redis
      - rabbitmq

  notification-service:
    build:
      context: ./services/notification-service
    ports:
      - "8008:8008"
    environment:
      - DATABASE_URL=postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql:5432/notification_db
      - REDIS_URL=redis://:changeme-redis@redis:6379/7
      - RABBITMQ_URL=amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq:5672/
    depends_on:
      - postgresql
      - redis
      - rabbitmq

volumes:
  postgres-data:
```

### 6.2 로컬 개발 실행

```bash
# 데이터 계층만 먼저 시작
docker compose up -d postgresql redis rabbitmq elasticsearch

# DB 초기화 대기 (약 10초)
sleep 10

# 개별 서비스 로컬 실행 (가상환경 사용)
cd services/user-service
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 환경 변수 설정
export DATABASE_URL="postgresql+asyncpg://ecommerce_admin:changeme-postgres@localhost:5432/user_db"
export REDIS_URL="redis://:changeme-redis@localhost:6379/0"
export RABBITMQ_URL="amqp://ecommerce_admin:changeme-rabbitmq@localhost:5672/"

# DB 마이그레이션
alembic upgrade head

# 서비스 실행 (핫 리로드)
uvicorn src.main:app --reload --host 0.0.0.0 --port 8001

# API 문서 접속: http://localhost:8001/docs
```

### 6.3 테스트 실행

```bash
# 단위 테스트
cd services/user-service
pytest tests/ -v

# 커버리지 포함
pytest tests/ -v --cov=src --cov-report=html

# 특정 테스트 실행
pytest tests/test_api/test_users.py -v -k "test_register"

# 전체 서비스 테스트 (프로젝트 루트에서)
cd /Users/ywlee/sideproejct/service_infra
for svc in user product order payment delivery search review notification; do
  echo "=== Testing ${svc}-service ==="
  cd services/${svc}-service && pytest tests/ -v && cd ../..
done
```
