# 05. 모니터링 및 옵저버빌리티

## 1. Prometheus 메트릭 수집 설정

### 1.1 kube-prometheus-stack 설치

기존 tart-infra의 platform 클러스터에 설치된 Prometheus를 활용한다. 이커머스 서비스 메트릭 수집을 위한 추가 설정을 진행한다.

```bash
# 기존 설치 확인
kubectl --kubeconfig kubeconfig/platform.yaml -n monitoring get pods

# ServiceMonitor 추가 (이커머스 서비스)
for svc in user product order payment delivery search review notification; do
cat <<EOF | kubectl --kubeconfig kubeconfig/dev.yaml apply -f -
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: ${svc}-service-monitor
  namespace: ecommerce
  labels:
    app: ${svc}-service
    release: prometheus
spec:
  selector:
    matchLabels:
      app: ${svc}-service
  endpoints:
  - port: http
    path: /metrics
    interval: 15s
    scrapeTimeout: 10s
  namespaceSelector:
    matchNames:
    - ecommerce
EOF
done
```

### 1.2 FastAPI 서비스 메트릭 노출

각 서비스에 Prometheus 메트릭 엔드포인트를 추가한다.

```python
# services/{service-name}/src/middleware/metrics.py
from prometheus_client import Counter, Histogram, Gauge, generate_latest, CONTENT_TYPE_LATEST
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
import time

# 커스텀 메트릭 정의
REQUEST_COUNT = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'endpoint', 'status_code', 'service']
)

REQUEST_LATENCY = Histogram(
    'http_request_duration_seconds',
    'HTTP request latency in seconds',
    ['method', 'endpoint', 'service'],
    buckets=[0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0]
)

ACTIVE_REQUESTS = Gauge(
    'http_active_requests',
    'Number of active HTTP requests',
    ['service']
)

# 비즈니스 메트릭
ORDER_TOTAL = Counter(
    'ecommerce_orders_total',
    'Total orders created',
    ['status']  # PENDING, CONFIRMED, CANCELLED
)

PAYMENT_AMOUNT = Counter(
    'ecommerce_payment_amount_total',
    'Total payment amount in KRW',
    ['method']  # CARD, BANK_TRANSFER, etc.
)

SEARCH_QUERIES = Counter(
    'ecommerce_search_queries_total',
    'Total search queries',
    ['result_count_bucket']  # 0, 1-10, 11-50, 50+
)

DB_POOL_SIZE = Gauge(
    'db_connection_pool_size',
    'Database connection pool size',
    ['service', 'state']  # active, idle
)

class MetricsMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        service_name = "user-service"  # 서비스별로 변경

        if request.url.path == "/metrics":
            return Response(
                content=generate_latest(),
                media_type=CONTENT_TYPE_LATEST,
            )

        ACTIVE_REQUESTS.labels(service=service_name).inc()
        start_time = time.time()

        try:
            response = await call_next(request)
            duration = time.time() - start_time

            REQUEST_COUNT.labels(
                method=request.method,
                endpoint=request.url.path,
                status_code=response.status_code,
                service=service_name,
            ).inc()

            REQUEST_LATENCY.labels(
                method=request.method,
                endpoint=request.url.path,
                service=service_name,
            ).observe(duration)

            return response
        finally:
            ACTIVE_REQUESTS.labels(service=service_name).dec()
```

### 1.3 데이터 계층 메트릭

```yaml
# PostgreSQL exporter ServiceMonitor
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: postgresql-monitor
  namespace: ecommerce-data
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: postgresql
  endpoints:
  - port: metrics
    interval: 30s

---
# Redis exporter ServiceMonitor
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: redis-monitor
  namespace: ecommerce-data
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: redis
  endpoints:
  - port: metrics
    interval: 15s

---
# RabbitMQ exporter ServiceMonitor
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: rabbitmq-monitor
  namespace: ecommerce-data
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: rabbitmq
  endpoints:
  - port: metrics
    interval: 15s
```

---

## 2. Grafana 대시보드

### 2.1 접속 정보

```bash
# Grafana 접속
open http://$(tart ip platform-worker1):30300
# 계정: admin / admin
```

### 2.2 이커머스 KPI 대시보드

Grafana에 다음 대시보드를 JSON으로 임포트한다.

#### 대시보드 1: 이커머스 비즈니스 KPI

```json
{
  "title": "이커머스 비즈니스 KPI",
  "panels": [
    {
      "title": "주문 수 (분당)",
      "type": "stat",
      "targets": [{"expr": "sum(rate(ecommerce_orders_total[5m])) * 60"}]
    },
    {
      "title": "결제 금액 (시간당)",
      "type": "stat",
      "targets": [{"expr": "sum(rate(ecommerce_payment_amount_total[1h]))"}]
    },
    {
      "title": "주문 상태별 분포",
      "type": "piechart",
      "targets": [{"expr": "sum by (status) (ecommerce_orders_total)"}]
    },
    {
      "title": "검색 쿼리 (분당)",
      "type": "timeseries",
      "targets": [{"expr": "sum(rate(ecommerce_search_queries_total[5m])) * 60"}]
    }
  ]
}
```

#### 대시보드 2: 서비스 성능 모니터링

주요 PromQL 쿼리:

```promql
# 서비스별 요청 수 (초당)
sum by (service) (rate(http_requests_total[5m]))

# 서비스별 P95 레이턴시
histogram_quantile(0.95, sum by (le, service) (rate(http_request_duration_seconds_bucket[5m])))

# 서비스별 P99 레이턴시
histogram_quantile(0.99, sum by (le, service) (rate(http_request_duration_seconds_bucket[5m])))

# 서비스별 에러율
sum by (service) (rate(http_requests_total{status_code=~"5.."}[5m]))
/ sum by (service) (rate(http_requests_total[5m])) * 100

# 활성 요청 수
sum by (service) (http_active_requests)

# DB 커넥션 풀 사용률
db_connection_pool_size{state="active"}
/ (db_connection_pool_size{state="active"} + db_connection_pool_size{state="idle"}) * 100
```

#### 대시보드 3: 데이터 계층 모니터링

```promql
# PostgreSQL 활성 연결 수
pg_stat_activity_count{state="active"}

# PostgreSQL 트랜잭션 수 (초당)
rate(pg_stat_database_xact_commit[5m]) + rate(pg_stat_database_xact_rollback[5m])

# PostgreSQL 캐시 히트율
pg_stat_database_blks_hit / (pg_stat_database_blks_hit + pg_stat_database_blks_read) * 100

# Redis 메모리 사용량
redis_memory_used_bytes / redis_memory_max_bytes * 100

# Redis 명령 처리량 (초당)
rate(redis_commands_processed_total[5m])

# Redis 히트율
rate(redis_keyspace_hits_total[5m])
/ (rate(redis_keyspace_hits_total[5m]) + rate(redis_keyspace_misses_total[5m])) * 100

# RabbitMQ 큐 메시지 수
rabbitmq_queue_messages{queue=~"order_queue|payment_queue|notification_queue"}

# RabbitMQ 큐 소비 속도 (초당)
rate(rabbitmq_queue_messages_delivered_total[5m])

# RabbitMQ DLQ 메시지 수 (0이어야 정상)
rabbitmq_queue_messages{queue="dead_letter_queue"}

# Elasticsearch 인덱스 문서 수
elasticsearch_indices_docs_total{index="products"}

# Elasticsearch 검색 레이턴시
rate(elasticsearch_indices_search_query_time_seconds[5m])
/ rate(elasticsearch_indices_search_query_total[5m])
```

### 2.3 Grafana 대시보드 프로비저닝

```bash
# Grafana ConfigMap으로 대시보드 자동 프로비저닝
cat <<'EOF' | kubectl --kubeconfig kubeconfig/platform.yaml -n monitoring apply -f -
apiVersion: v1
kind: ConfigMap
metadata:
  name: ecommerce-dashboards
  namespace: monitoring
  labels:
    grafana_dashboard: "1"
data:
  ecommerce-kpi.json: |
    {
      "annotations": {"list": []},
      "title": "이커머스 KPI",
      "uid": "ecommerce-kpi",
      "panels": [
        {
          "title": "주문 수 (5분 평균)",
          "type": "stat",
          "gridPos": {"h": 4, "w": 6, "x": 0, "y": 0},
          "targets": [
            {"expr": "sum(rate(ecommerce_orders_total[5m])) * 60", "legendFormat": "orders/min"}
          ]
        },
        {
          "title": "서비스 P95 레이턴시",
          "type": "timeseries",
          "gridPos": {"h": 8, "w": 12, "x": 0, "y": 4},
          "targets": [
            {"expr": "histogram_quantile(0.95, sum by (le, service) (rate(http_request_duration_seconds_bucket[5m])))", "legendFormat": "{{service}}"}
          ]
        }
      ]
    }
EOF
```

---

## 3. Loki 로그 수집

### 3.1 Loki 설치 확인

```bash
# platform 클러스터의 Loki 상태 확인
kubectl --kubeconfig kubeconfig/platform.yaml -n logging get pods

# Promtail이 모든 노드에서 실행 중인지 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n logging get pods -l app=promtail -o wide
```

### 3.2 FastAPI 구조화 로깅

```python
# services/{service-name}/src/middleware/logging.py
import structlog
import logging
from starlette.middleware.base import BaseHTTPMiddleware
from fastapi import Request
import time
import uuid

# structlog 설정
structlog.configure(
    processors=[
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso"),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        structlog.processors.JSONRenderer(),
    ],
    wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
    logger_factory=structlog.PrintLoggerFactory(),
)

logger = structlog.get_logger()

class LoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        request_id = str(uuid.uuid4())[:8]
        start_time = time.time()

        # 컨텍스트 변수 설정
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(
            request_id=request_id,
            service="user-service",
            method=request.method,
            path=request.url.path,
            client_ip=request.client.host if request.client else "unknown",
        )

        logger.info("request_started")

        try:
            response = await call_next(request)
            duration = time.time() - start_time

            logger.info(
                "request_completed",
                status_code=response.status_code,
                duration_ms=round(duration * 1000, 2),
            )
            return response
        except Exception as e:
            duration = time.time() - start_time
            logger.error(
                "request_failed",
                error=str(e),
                duration_ms=round(duration * 1000, 2),
            )
            raise
```

### 3.3 Grafana에서 Loki 로그 조회

```
# Loki LogQL 쿼리 예시

# 특정 서비스 로그
{namespace="ecommerce", app="user-service"}

# 에러 로그만 필터
{namespace="ecommerce"} |= "ERROR"

# JSON 파싱 후 필터
{namespace="ecommerce", app="order-service"} | json | level="error"

# 주문 생성 로그
{namespace="ecommerce", app="order-service"} |= "order_created"

# 느린 요청 (1초 이상)
{namespace="ecommerce"} | json | duration_ms > 1000

# 특정 request_id 추적
{namespace="ecommerce"} |= "abc12345"

# 서비스별 에러 수 (메트릭 변환)
sum by (app) (count_over_time({namespace="ecommerce"} |= "ERROR" [5m]))

# DLQ 메시지 로그
{namespace="ecommerce-data", app="rabbitmq"} |= "dead_letter"
```

---

## 4. Jaeger 분산 트레이싱

### 4.1 Jaeger 설치

```bash
# Jaeger Helm 저장소 추가
helm repo add jaegertracing https://jaegertracing.github.io/helm-charts
helm repo update

# Jaeger 설치 (all-in-one 모드)
helm install jaeger jaegertracing/jaeger \
  --kubeconfig kubeconfig/platform.yaml \
  --namespace tracing \
  --create-namespace \
  --set provisionDataStore.cassandra=false \
  --set allInOne.enabled=true \
  --set allInOne.resources.requests.cpu=100m \
  --set allInOne.resources.requests.memory=256Mi \
  --set allInOne.resources.limits.cpu=500m \
  --set allInOne.resources.limits.memory=1Gi \
  --set storage.type=memory \
  --set query.service.type=NodePort \
  --set query.service.nodePort=30686 \
  --set agent.enabled=true

# Jaeger UI 접속
open http://$(tart ip platform-worker1):30686
```

### 4.2 FastAPI 트레이싱 연동

```python
# services/{service-name}/src/middleware/tracing.py
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.exporter.jaeger.thrift import JaegerExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource

from src.config import settings

def setup_tracing(app, engine):
    """FastAPI 앱에 Jaeger 트레이싱 설정"""
    resource = Resource.create({
        "service.name": settings.SERVICE_NAME,
        "service.version": settings.VERSION,
        "deployment.environment": "dev",
    })

    provider = TracerProvider(resource=resource)

    jaeger_exporter = JaegerExporter(
        agent_host_name=settings.JAEGER_AGENT_HOST,
        agent_port=settings.JAEGER_AGENT_PORT,
    )

    provider.add_span_processor(BatchSpanProcessor(jaeger_exporter))
    trace.set_tracer_provider(provider)

    # FastAPI 자동 계측
    FastAPIInstrumentor.instrument_app(app)

    # SQLAlchemy 자동 계측
    SQLAlchemyInstrumentor().instrument(engine=engine)

    # httpx 자동 계측 (서비스 간 호출 추적)
    HTTPXClientInstrumentor().instrument()
```

### 4.3 트레이스 전파

서비스 간 호출 시 트레이스 컨텍스트를 전파한다.

```python
# services/order-service/src/services/order.py
import httpx
from opentelemetry import trace
from opentelemetry.propagate import inject

tracer = trace.get_tracer(__name__)

async def create_order(order_data: dict):
    with tracer.start_as_current_span("create_order") as span:
        span.set_attribute("order.user_id", order_data["user_id"])

        # 상품 정보 조회 (트레이스 컨텍스트 자동 전파)
        async with httpx.AsyncClient() as client:
            headers = {}
            inject(headers)  # 트레이스 헤더 주입

            product_resp = await client.get(
                f"{settings.PRODUCT_SERVICE_URL}/api/v1/products/{order_data['product_id']}",
                headers=headers,
            )

        span.set_attribute("product.price", product_resp.json()["price"])
        # ... 주문 처리 로직
```

---

## 5. AlertManager 알림 규칙

### 5.1 이커머스 전용 알림 규칙

```yaml
# platform/monitoring/prometheus/ecommerce-rules.yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: ecommerce-alerts
  namespace: monitoring
  labels:
    release: prometheus
spec:
  groups:
  - name: ecommerce.service
    rules:
    # 서비스 다운
    - alert: ServiceDown
      expr: up{namespace="ecommerce"} == 0
      for: 1m
      labels:
        severity: critical
      annotations:
        summary: "서비스 다운: {{ $labels.app }}"
        description: "{{ $labels.app }}이 1분 이상 응답하지 않습니다."

    # 높은 에러율
    - alert: HighErrorRate
      expr: |
        sum by (service) (rate(http_requests_total{status_code=~"5..", namespace="ecommerce"}[5m]))
        / sum by (service) (rate(http_requests_total{namespace="ecommerce"}[5m])) > 0.05
      for: 2m
      labels:
        severity: warning
      annotations:
        summary: "높은 에러율: {{ $labels.service }} ({{ $value | humanizePercentage }})"

    # 높은 레이턴시
    - alert: HighLatency
      expr: |
        histogram_quantile(0.95, sum by (le, service) (rate(http_request_duration_seconds_bucket{namespace="ecommerce"}[5m]))) > 2
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "P95 레이턴시 2초 초과: {{ $labels.service }}"

    # Pod Crash Looping
    - alert: PodCrashLooping
      expr: rate(kube_pod_container_status_restarts_total{namespace="ecommerce"}[15m]) > 0
      for: 5m
      labels:
        severity: critical
      annotations:
        summary: "Pod 재시작 반복: {{ $labels.pod }}"

  - name: ecommerce.business
    rules:
    # 주문 처리 중단
    - alert: NoOrdersProcessed
      expr: sum(rate(ecommerce_orders_total[10m])) == 0
      for: 10m
      labels:
        severity: critical
      annotations:
        summary: "10분간 주문이 처리되지 않음"

    # DLQ 메시지 누적
    - alert: DLQMessagesAccumulating
      expr: rabbitmq_queue_messages{queue="dead_letter_queue"} > 100
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "DLQ에 {{ $value }}건의 실패 메시지 누적"

    # 결제 실패율 급증
    - alert: HighPaymentFailureRate
      expr: |
        rate(ecommerce_orders_total{status="CANCELLED"}[5m])
        / rate(ecommerce_orders_total[5m]) > 0.1
      for: 5m
      labels:
        severity: critical
      annotations:
        summary: "결제 실패율 10% 초과"

  - name: ecommerce.data
    rules:
    # PostgreSQL 연결 한계 도달
    - alert: PostgreSQLConnectionsNearLimit
      expr: pg_stat_activity_count / pg_settings_max_connections > 0.8
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "PostgreSQL 연결 수 80% 초과 ({{ $value | humanizePercentage }})"

    # Redis 메모리 한계 도달
    - alert: RedisMemoryNearLimit
      expr: redis_memory_used_bytes / redis_memory_max_bytes > 0.9
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "Redis 메모리 90% 초과"

    # RabbitMQ 큐 적체
    - alert: RabbitMQQueueBacklog
      expr: rabbitmq_queue_messages > 10000
      for: 5m
      labels:
        severity: warning
      annotations:
        summary: "RabbitMQ 큐 {{ $labels.queue }}에 {{ $value }}건 적체"

    # Elasticsearch 클러스터 상태
    - alert: ElasticsearchClusterUnhealthy
      expr: elasticsearch_cluster_health_status{color="red"} == 1
      for: 1m
      labels:
        severity: critical
      annotations:
        summary: "Elasticsearch 클러스터 상태 RED"
```

### 5.2 AlertManager 규칙 적용

```bash
kubectl --kubeconfig kubeconfig/platform.yaml apply -f \
  platform/monitoring/prometheus/ecommerce-rules.yaml

# 알림 규칙 확인
kubectl --kubeconfig kubeconfig/platform.yaml -n monitoring \
  get prometheusrules

# AlertManager UI에서 확인
open http://$(tart ip platform-worker1):30903
```

---

## 6. SLA/SLO 정의

### 6.1 서비스 수준 목표 (SLO)

| SLI (지표) | SLO (목표) | 측정 방법 |
|------------|-----------|----------|
| 가용성 | 99.9% (월간) | `sum(rate(http_requests_total{status_code!~"5.."}[30d])) / sum(rate(http_requests_total[30d]))` |
| P95 레이턴시 | < 500ms | `histogram_quantile(0.95, ...)` |
| P99 레이턴시 | < 2s | `histogram_quantile(0.99, ...)` |
| 에러율 | < 1% | `rate(http_requests_total{status_code=~"5.."}[5m]) / rate(http_requests_total[5m])` |
| 주문 처리 시간 | < 3s (P95) | 주문 생성 ~ 확정까지 시간 |
| 검색 응답 시간 | < 200ms (P95) | search-service API 레이턴시 |
| 메시지 처리 지연 | < 5s (P95) | RabbitMQ publish ~ consumer ack 시간 |
| DB 쿼리 시간 | < 100ms (P95) | SQLAlchemy 쿼리 실행 시간 |

### 6.2 에러 버짓 (Error Budget)

```
월간 가용성 SLO: 99.9%
월간 총 시간: 30일 * 24시간 * 60분 = 43,200분
허용 다운타임: 43,200 * 0.001 = 43.2분/월

에러 버짓 소진율 쿼리:
1 - (sum(rate(http_requests_total{status_code!~"5.."}[1h]))
    / sum(rate(http_requests_total[1h])))
/ (1 - 0.999)
```

### 6.3 SLO 대시보드 쿼리

```promql
# 30일 가용성
1 - (
  sum(rate(http_requests_total{status_code=~"5..", namespace="ecommerce"}[30d]))
  / sum(rate(http_requests_total{namespace="ecommerce"}[30d]))
)

# 에러 버짓 남은 비율
(0.001 - (
  sum(rate(http_requests_total{status_code=~"5..", namespace="ecommerce"}[30d]))
  / sum(rate(http_requests_total{namespace="ecommerce"}[30d]))
)) / 0.001 * 100

# 서비스별 SLO 달성률
(
  sum by (service) (rate(http_requests_total{status_code!~"5.."}[24h]))
  / sum by (service) (rate(http_requests_total[24h]))
) * 100
```
