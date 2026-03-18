# 초보자를 위한 시작 가이드

> Apple Silicon Mac 한 대에서 이커머스 플랫폼을 처음부터 끝까지 구축하는 완전한 가이드

---

## 이 프로젝트는 무엇인가?

쿠팡/지마켓 같은 이커머스 플랫폼을 **8개의 독립된 마이크로서비스**로 분리하여 설계하고, **Kubernetes** 위에서 운영하는 프로젝트다. 클라우드 없이 **Mac 한 대**에서 가상 머신(VM)을 만들어 실제 프로덕션과 동일한 환경을 로컬에 재현한다.

### 왜 이렇게 복잡하게?

실무에서는 하나의 거대한 서버(모놀리스) 대신, 기능별로 나눈 작은 서비스들이 서로 통신하는 **마이크로서비스 아키텍처**를 사용한다. 이 프로젝트는 그 전체 과정을 직접 경험할 수 있게 해준다.

```
사용자 요청 흐름 (주문 예시):

[사용자] → [API Gateway] → [Order Service] → [Payment Service]
                                    ↓               ↓
                           [Product Service]  [Notification Service]
                           (재고 차감)         (주문 완료 알림)
                                    ↓
                           [Delivery Service]
                           (배송 시작)
```

### 8개 서비스가 하는 일

| 서비스 | 역할 | 비유 |
|--------|------|------|
| **User Service** | 회원가입, 로그인, 인증 | 쇼핑몰의 회원 데스크 |
| **Product Service** | 상품 등록/조회, 재고 관리 | 상품 진열대 + 창고 |
| **Order Service** | 주문 생성, 상태 관리, Saga 조율 | 주문서 처리 센터 |
| **Payment Service** | 결제 처리, 환불, 원장 관리 | 결제 카운터 |
| **Delivery Service** | 배송 상태 추적, 배송 상태 머신 | 택배 추적 시스템 |
| **Search Service** | 한국어 검색 (Nori 형태소 분석) | 상품 검색 엔진 |
| **Review Service** | 상품 리뷰, 구매 인증 | 리뷰 게시판 |
| **Notification Service** | 이메일, SMS, 푸시 알림 | 알림 발송 시스템 |

---

## 전체 구조 한눈에 보기

```
┌─────────── Mac (Apple Silicon M4 Max, 128GB RAM) ──────────┐
│                                                             │
│  ┌─── Tart VM Layer (가상 머신) ───────────────────────┐   │
│  │                                                     │   │
│  │  platform 클러스터: 모니터링, CI/CD, Harbor(레지스트리)│   │
│  │  dev 클러스터     : 개발 환경, 서비스 배포           │   │
│  │  staging 클러스터 : 배포 전 검증 환경               │   │
│  │  prod 클러스터    : 프로덕션 운영 환경               │   │
│  │                                                     │   │
│  │  총 10개 VM / 21 vCPU / ~71.5 GB RAM                │   │
│  └─────────────────────────────────────────────────────┘   │
│                                                             │
│  ┌─── 각 클러스터 내부 구조 ───────────────────────────┐   │
│  │                                                     │   │
│  │  NGINX Ingress (외부 트래픽 → 서비스 라우팅)         │   │
│  │       ↓                                             │   │
│  │  Cilium CNI (eBPF 네트워킹 + 보안 정책)             │   │
│  │       ↓                                             │   │
│  │  ┌─────────────────────────────────────────────┐   │   │
│  │  │  ecommerce 네임스페이스 (8개 서비스 Pod)     │   │   │
│  │  └─────────────────────────────────────────────┘   │   │
│  │  ┌─────────────────────────────────────────────┐   │   │
│  │  │  ecommerce-data 네임스페이스                 │   │   │
│  │  │  PostgreSQL / Redis / RabbitMQ / Elasticsearch│   │   │
│  │  └─────────────────────────────────────────────┘   │   │
│  └─────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

---

## 핵심 개념 5분 정리

시작하기 전에, 이 프로젝트에서 반복적으로 등장하는 핵심 개념을 먼저 이해하자.

### 1. Kubernetes (K8s)
컨테이너(Docker로 만든 앱 패키지)를 자동으로 배포하고 관리하는 플랫폼. "컨테이너의 운영체제"라고 생각하면 된다.

- **Pod**: 컨테이너를 감싸는 최소 실행 단위
- **Service**: Pod에 접근하기 위한 고정 주소 (Pod는 수시로 생성/삭제되므로)
- **Namespace**: 리소스를 논리적으로 분리하는 공간 (이 프로젝트에서는 `ecommerce`, `ecommerce-data`)
- **Helm**: K8s 앱의 패키지 매니저 (apt, brew 같은 것)

### 2. Database per Service
각 서비스가 자기만의 데이터베이스를 갖는 패턴. Order Service는 orders DB만, User Service는 users DB만 접근한다. 서비스 간 데이터가 필요하면 API나 이벤트로 통신한다.

### 3. 이벤트 기반 통신 (RabbitMQ)
서비스 간 직접 호출 대신 "메시지"를 보내는 방식. 주문이 생성되면 `order.created` 이벤트를 발행하고, 관심 있는 서비스(결제, 알림)가 이를 구독한다.

```
Order Service → [RabbitMQ] → Payment Service (결제 처리)
                           → Notification Service (알림 발송)
                           → Delivery Service (배송 준비)
```

### 4. Saga 패턴
분산 환경에서 여러 서비스에 걸친 작업을 일관되게 처리하는 패턴. 결제 실패 시 이미 차감된 재고를 복구(보상 트랜잭션)하는 식으로 동작한다.

### 5. GitOps (ArgoCD)
Git 저장소의 코드가 곧 "원하는 상태"이고, ArgoCD가 이를 감시하여 Kubernetes에 자동 반영한다. Git에 push하면 자동 배포되는 구조.

---

## 사전 준비

### 하드웨어 요구사항

| 항목 | 최소 사양 | 권장 사양 |
|------|----------|----------|
| Mac | Apple Silicon (M1 이상) | M4 Max |
| RAM | **64 GB** | 128 GB |
| 디스크 여유 | 100 GB | 200 GB+ |
| macOS | 13 Ventura 이상 | 최신 버전 |

> **중요**: 10개 VM을 동시에 실행하므로 64GB 이상 RAM이 필수다. 16GB/32GB Mac에서는 클러스터 수를 줄여 dev 1개만 운영할 수 있다.

### 소프트웨어 설치

```bash
# 1. Homebrew 설치 (이미 있으면 건너뛰기)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 2. 필수 도구 한 번에 설치
brew install tart kubectl helm jq sshpass terraform

# 3. 설치 확인
tart --version      # VM 관리 도구
kubectl version --client  # Kubernetes CLI
helm version         # K8s 패키지 매니저
jq --version         # JSON 파서
```

각 도구의 역할:

| 도구 | 하는 일 | 비유 |
|------|---------|------|
| `tart` | Mac에서 ARM64 Linux VM 생성/관리 | VirtualBox의 Apple Silicon 버전 |
| `kubectl` | Kubernetes 클러스터 제어 | K8s의 리모컨 |
| `helm` | K8s 앱 설치/업그레이드 | K8s의 앱스토어 |
| `jq` | JSON 데이터 추출/가공 | 설정 파일 파서 |
| `sshpass` | VM에 비밀번호로 자동 SSH 접속 | 자동 로그인 도구 |

### 프로젝트 클론

```bash
git clone <repository-url> service_infra
cd service_infra
```

---

## Step 1: VM 생성 및 Kubernetes 클러스터 부트스트랩

### 1.1 클러스터 구조 이해

이 프로젝트는 4개의 Kubernetes 클러스터를 사용한다. 처음 시작할 때는 **dev 클러스터 1개만** 먼저 만드는 것을 추천한다.

| 클러스터 | 용도 | VM 수 | 메모리 |
|----------|------|-------|--------|
| **dev** | 개발/테스트 | 2 (master + worker) | 12 GB |
| platform | 모니터링, CI/CD, Harbor | 3 | 24 GB |
| staging | 배포 전 검증 | 2 | 12 GB |
| prod | 프로덕션 | 3 | 19 GB |

### 1.2 dev 클러스터 생성 (초보자 권장)

```bash
# VM 생성 및 K8s 클러스터 부트스트랩
make setup-cluster ENV=dev
```

이 명령이 내부적으로 하는 일:
1. `tart`로 Ubuntu ARM64 VM 2개 생성 (master, worker)
2. 각 VM에 containerd + kubeadm 설치
3. master 노드에서 `kubeadm init` 실행
4. worker 노드를 클러스터에 조인
5. Cilium CNI 네트워크 플러그인 설치

### 1.3 클러스터 확인

```bash
# kubeconfig 설정
export KUBECONFIG=../tart-infra/kubeconfig/dev.yaml

# 노드 상태 확인 - 모든 노드가 Ready여야 한다
kubectl get nodes
```

예상 출력:
```
NAME          STATUS   ROLES           AGE   VERSION
dev-master    Ready    control-plane   5m    v1.31.x
dev-worker1   Ready    <none>          3m    v1.31.x
```

### 1.4 네임스페이스 및 보안 정책 적용

```bash
# 네임스페이스 + RBAC + NetworkPolicy + Pod Security 생성
make setup-namespaces ENV=dev
```

이 명령이 만드는 것:
- `ecommerce` 네임스페이스: 8개 서비스가 배포될 공간
- `ecommerce-data` 네임스페이스: 데이터베이스들이 배포될 공간
- 두 네임스페이스 모두 **Pod Security Standards restricted** 프로파일 적용
- 서비스 간 네트워크 통신 제한 정책 (최소 권한 원칙)

> 자세한 인프라 구축 과정은 [01-infrastructure.md](01-infrastructure.md) 참조

---

## Step 2: 데이터 레이어 배포

### 2.1 전체 데이터 레이어 한 번에 배포

```bash
make deploy-data ENV=dev
```

이 명령이 Helm으로 설치하는 것:

| 데이터 저장소 | 버전 | 역할 | 네임스페이스 |
|--------------|------|------|-------------|
| **PostgreSQL** | 16.6.0 | 서비스별 데이터베이스 (7개 DB) | ecommerce-data |
| **Redis** | 7.4.2 | 캐시, 세션, 장바구니 | ecommerce-data |
| **RabbitMQ** | 4.0.5 | 서비스 간 이벤트 메시징 | ecommerce-data |
| **Elasticsearch** | 8.17.0 | 상품 검색 (Nori 한국어 분석) | ecommerce-data |

### 2.2 데이터 레이어 동작 확인

```bash
# Pod 상태 확인 - 모두 Running이어야 한다
kubectl get pods -n ecommerce-data

# PostgreSQL 접속 테스트
kubectl exec -it -n ecommerce-data postgresql-0 -- \
  psql -U ecommerce_admin -d postgres -c "\l"
```

PostgreSQL에는 7개 데이터베이스가 자동 생성된다:
```
ecommerce_users        ← User Service
ecommerce_products     ← Product Service
ecommerce_orders       ← Order Service
ecommerce_payments     ← Payment Service
ecommerce_deliveries   ← Delivery Service
ecommerce_reviews      ← Review Service
ecommerce_notifications ← Notification Service
```

### 2.3 각 데이터 저장소의 역할

```
┌─────────────────── 데이터 흐름 ───────────────────┐
│                                                    │
│  User Service ─→ PostgreSQL (users DB)             │
│       │                                            │
│       └─→ Redis (세션/토큰 캐시)                    │
│                                                    │
│  Product Service ─→ PostgreSQL (products DB)       │
│       │                                            │
│       ├─→ Redis (인기 상품 캐시)                    │
│       └─→ Elasticsearch (상품 검색 인덱스)          │
│                                                    │
│  Order Service ─→ PostgreSQL (orders DB)           │
│       │                                            │
│       └─→ RabbitMQ (order.created 이벤트 발행)     │
│            ├─→ Payment Service가 구독              │
│            ├─→ Notification Service가 구독          │
│            └─→ Delivery Service가 구독             │
│                                                    │
│  RabbitMQ 토폴로지:                                │
│    Exchange: ecommerce.events (topic)              │
│    DLX: ecommerce.dlx (fanout) → 실패 메시지 보관  │
│    Queues: order.events, payment.events, ...       │
└────────────────────────────────────────────────────┘
```

> 자세한 데이터 레이어 구성은 [02-data-layer.md](02-data-layer.md) 참조

---

## Step 3: 마이크로서비스 빌드 및 배포

### 3.1 서비스 코드 구조 이해

모든 서비스는 동일한 디렉토리 구조를 따른다:

```
services/user-service/
├── src/
│   ├── main.py           ← FastAPI 앱 진입점
│   ├── config.py          ← 환경 변수 설정
│   ├── api/v1/router.py   ← REST API 엔드포인트
│   ├── models/            ← SQLAlchemy DB 모델
│   ├── schemas/           ← Pydantic 요청/응답 스키마
│   ├── repositories/      ← DB 접근 계층
│   ├── services/          ← 비즈니스 로직
│   └── events/            ← RabbitMQ 이벤트 발행/구독
├── tests/                 ← 테스트 코드
├── helm/                  ← Kubernetes 배포 설정
├── Dockerfile             ← Docker 이미지 빌드
└── requirements.txt       ← Python 의존성
```

**계층 구조가 중요한 이유**: 각 계층이 명확한 책임을 가져 코드 수정이 용이하다.

```
요청 흐름: API(router) → Service(비즈니스 로직) → Repository(DB 접근) → Model(DB 매핑)
```

### 3.2 Docker 이미지 빌드

```bash
# 모든 서비스 이미지 빌드
make build

# 또는 특정 서비스만 빌드
make build-user-service
make build-order-service
```

### 3.3 Harbor 레지스트리에 이미지 푸시

> Harbor는 Docker Hub 같은 컨테이너 이미지 저장소인데, 우리 로컬 환경에 직접 설치하여 사용한다. platform 클러스터가 필요하다.

```bash
# platform 클러스터에 Harbor 설치 (최초 1회)
make setup-harbor

# 이미지 푸시
make push
```

이미지는 `harbor.ecommerce.local:30443/ecommerce/` 경로에 저장된다.

### 3.4 서비스 배포

```bash
# 모든 서비스를 dev 클러스터에 배포
make deploy-services ENV=dev

# 또는 특정 서비스만 배포
make deploy-svc-user-service ENV=dev
```

### 3.5 배포 확인

```bash
# 서비스 Pod 상태 확인
kubectl get pods -n ecommerce

# 모든 Pod가 Running 상태인지 확인
# NAME                                    READY   STATUS    RESTARTS   AGE
# user-service-xxx-xxx                    1/1     Running   0          1m
# product-service-xxx-xxx                 1/1     Running   0          1m
# order-service-xxx-xxx                   1/1     Running   0          1m
# ...
```

> 자세한 서비스 구현 설명은 [03-services.md](03-services.md) 참조

---

## Step 4: 플랫폼 서비스 설정 (모니터링, CI/CD)

### 4.1 전체 플랫폼 한 번에 설치

```bash
# platform 클러스터에 전체 플랫폼 설치
make setup-platform
```

이 명령이 설치하는 것:

| 서비스 | 역할 | 접속 방법 |
|--------|------|----------|
| **Harbor** | 컨테이너 이미지 저장소 | `https://harbor.ecommerce.local:30443` |
| **ArgoCD** | GitOps 자동 배포 | `kubectl port-forward -n argocd svc/argocd-server 8080:443` |
| **Prometheus + Grafana** | 메트릭 수집 + 대시보드 | `make port-forward` (localhost:3000) |
| **Loki + Promtail** | 로그 수집 + 검색 | Grafana에서 Loki 데이터소스로 조회 |
| **Jaeger** | 분산 트레이싱 | `kubectl port-forward -n tracing svc/jaeger-query 16686:16686` |

### 4.2 Grafana 대시보드 접속

```bash
# Grafana 포트 포워딩
make port-forward

# 브라우저에서 http://localhost:3000 접속
# 기본 계정: admin / admin (변경 권장)
```

### 4.3 ArgoCD로 GitOps 배포 확인

ArgoCD는 Git 저장소의 Helm 차트를 감시하여 변경이 감지되면 자동으로 Kubernetes에 배포한다. 8개 서비스 x 3개 환경 = 24개 Application을 ApplicationSet으로 관리한다.

> 자세한 배포/모니터링 설명은 [04-deployment.md](04-deployment.md), [05-monitoring.md](05-monitoring.md) 참조

---

## Step 5: 전체 시스템 동작 확인

### 5.1 빠른 상태 확인

```bash
# 현재 환경의 전체 상태 확인
make status ENV=dev
```

### 5.2 서비스별 API 테스트

```bash
# Ingress를 통한 API 호출 (Ingress가 설정된 경우)
# 또는 port-forward로 직접 접근

# User Service API 테스트
kubectl port-forward -n ecommerce svc/user-service 8001:8000 &
curl http://localhost:8001/api/v1/health

# Product Service API 테스트
kubectl port-forward -n ecommerce svc/product-service 8002:8000 &
curl http://localhost:8002/api/v1/health
```

### 5.3 주문 흐름 전체 테스트

주문 생성 → 결제 → 배송의 전체 흐름:

```bash
# 1. 회원 가입
curl -X POST http://localhost:8001/api/v1/users \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "password": "test1234", "name": "테스트"}'

# 2. 로그인 → JWT 토큰 획득
TOKEN=$(curl -s -X POST http://localhost:8001/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "test@example.com", "password": "test1234"}' | jq -r '.access_token')

# 3. 상품 조회
curl http://localhost:8002/api/v1/products

# 4. 주문 생성 (Saga 시작)
curl -X POST http://localhost:8003/api/v1/orders \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"items": [{"product_id": "...", "quantity": 1}]}'

# 이 시점에서 RabbitMQ를 통해:
# - Payment Service가 결제 처리
# - Product Service가 재고 차감
# - Notification Service가 주문 확인 알림 발송
# - Delivery Service가 배송 준비
```

### 5.4 로그 확인

```bash
# 특정 서비스 로그 확인
make logs SVC=order-service ENV=dev

# 또는 직접 kubectl 사용
kubectl logs -n ecommerce -l app.kubernetes.io/name=order-service -f --tail=50
```

---

## 자주 묻는 질문 (FAQ)

### Q: RAM이 32GB인데 돌릴 수 있나요?
dev 클러스터(12GB)만 생성하면 가능하다. `clusters.json`에서 dev 클러스터만 남기고 나머지를 제거하면 된다. 다만 platform 클러스터 없이는 Harbor, 모니터링 등을 사용할 수 없으므로 Docker Hub에서 직접 이미지를 pull하는 식으로 우회해야 한다.

### Q: Pod가 CrashLoopBackOff 상태입니다
```bash
# 로그 확인
kubectl logs -n ecommerce <pod-name> --previous

# 가장 흔한 원인:
# 1. 데이터 레이어(PostgreSQL 등)가 아직 Ready가 아닌 상태에서 서비스가 시작됨
# 2. 환경 변수(DB 주소, 비밀번호)가 잘못 설정됨
# 3. 메모리 부족 (리소스 limit 조정 필요)
```

### Q: PostgreSQL에 접속이 안 됩니다
```bash
# Pod 상태 확인
kubectl get pods -n ecommerce-data -l app.kubernetes.io/name=postgresql

# PostgreSQL 로그 확인
kubectl logs -n ecommerce-data postgresql-0

# 비밀번호 확인 (기본: changeme-postgres)
kubectl exec -it -n ecommerce-data postgresql-0 -- \
  psql -U postgres -c "SELECT 1"
```

### Q: RabbitMQ Management UI에 접속하려면?
```bash
kubectl port-forward -n ecommerce-data svc/rabbitmq 15672:15672
# 브라우저에서 http://localhost:15672
# 계정: ecommerce_admin / changeme-rabbitmq
```

### Q: 특정 서비스만 롤백하려면?
```bash
make rollback SVC=order-service ENV=dev
```

### Q: 전체를 처음부터 다시 시작하려면?
```bash
# 모든 서비스 삭제 (데이터 레이어는 유지)
make destroy ENV=dev

# 다시 배포
make deploy ENV=dev
```

---

## 디렉토리 구조 안내

```
service_infra/
├── services/                    # 8개 마이크로서비스 소스코드
│   ├── user-service/
│   ├── product-service/
│   ├── order-service/
│   ├── payment-service/
│   ├── delivery-service/
│   ├── search-service/
│   ├── review-service/
│   └── notification-service/
├── infrastructure/              # 쿠버네티스 인프라 매니페스트
│   ├── k8s/
│   │   ├── namespaces.yaml      # 네임스페이스 정의
│   │   ├── network-policies/    # 서비스 간 통신 제한 규칙
│   │   ├── rbac/                # 서비스 계정 권한 설정
│   │   ├── pod-security/        # Pod 보안 정책
│   │   └── ingress/             # 외부 트래픽 라우팅
│   └── scripts/                 # 자동화 스크립트
├── data/                        # 데이터 레이어 Helm values
│   ├── postgresql/
│   │   ├── values.yaml          # PostgreSQL Helm 설정
│   │   └── init-databases.sql   # 7개 DB 및 스키마 생성 SQL
│   ├── redis/values.yaml        # Redis Helm 설정
│   ├── rabbitmq/
│   │   ├── values.yaml          # RabbitMQ Helm 설정
│   │   └── definitions.json     # Exchange, Queue, Binding 정의
│   └── elasticsearch/values.yaml # Elasticsearch + Nori Helm 설정
├── platform/                    # 플랫폼 서비스
│   ├── argocd/                  # ArgoCD (GitOps 배포)
│   ├── monitoring/              # Prometheus + Grafana
│   ├── harbor/                  # Harbor (이미지 레지스트리)
│   └── ...
├── helm/                        # 공통 Helm 차트
├── .github/workflows/           # GitHub Actions CI 파이프라인
├── blog/                        # 블로그 시리즈 (상세 설명)
├── docs/                        # 기술 문서
├── Makefile                     # 빌드/배포 자동화 명령어
└── environments/                # 환경별 설정
```

---

## 다음 단계

### 심화 학습 로드맵

```
Phase 1: 기본 이해
├── 이 가이드를 따라 dev 클러스터 구축
├── docs/00-overview.md 읽기
└── blog/01-프로젝트-소개-및-아키텍처.md 읽기

Phase 2: 데이터 레이어 이해
├── docs/02-data-layer.md 읽기
├── data/ 디렉토리의 values.yaml 직접 분석
└── blog/04-데이터-레이어-구축.md 읽기

Phase 3: 서비스 코드 분석
├── services/user-service/ 코드 읽기 (가장 단순)
├── services/order-service/ 코드 읽기 (Saga 패턴)
├── docs/03-services.md 읽기
└── blog/05-마이크로서비스-구현-상세.md 읽기

Phase 4: 운영/DevOps
├── 전체 4개 클러스터 구축
├── CI/CD 파이프라인 설정
├── 모니터링 대시보드 구성
└── blog/07~09 시리즈 읽기
```

### 추천 문서 읽기 순서

| 순서 | 문서 | 내용 |
|------|------|------|
| 1 | [00-overview.md](00-overview.md) | 전체 아키텍처와 설계 원칙 |
| 2 | [01-infrastructure.md](01-infrastructure.md) | VM 생성, K8s 클러스터 구축 상세 |
| 3 | [02-data-layer.md](02-data-layer.md) | PostgreSQL, Redis, RabbitMQ, ES 구성 |
| 4 | [03-services.md](03-services.md) | FastAPI 서비스 개발 패턴 |
| 5 | [04-deployment.md](04-deployment.md) | Harbor, ArgoCD 배포 전략 |
| 6 | [05-monitoring.md](05-monitoring.md) | Prometheus, Grafana, Loki 모니터링 |
| 7 | [06-security.md](06-security.md) | NetworkPolicy, RBAC, 시크릿 관리 |
| 8 | [07-troubleshooting.md](07-troubleshooting.md) | 문제 발생 시 디버깅 가이드 |

### 기술 블로그 시리즈

더 깊은 설명과 "왜 이렇게 설계했는가"에 대한 내용은 [blog/](../blog/README.md) 디렉토리의 10편 시리즈를 참조하라.

---

## 크레딧 및 기술 스택 요약

| 분류 | 기술 | 버전 |
|------|------|------|
| 언어 | Python | 3.12 |
| 프레임워크 | FastAPI | - |
| DB | PostgreSQL (Bitnami) | 16.6.0 |
| 캐시 | Redis (Bitnami) | 7.4.2 |
| 메시징 | RabbitMQ (Bitnami) | 4.0.5 |
| 검색 | Elasticsearch (Bitnami) + Nori | 8.17.0 |
| 컨테이너 | Kubernetes (kubeadm) | 1.31 |
| CNI | Cilium (eBPF) | - |
| VM | Tart (Hypervisor.framework) | - |
| 배포 | ArgoCD + GitHub Actions | - |
| 레지스트리 | Harbor | - |
| 모니터링 | Prometheus + Grafana + Loki + Jaeger | - |
