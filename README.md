# E-Commerce Platform on Kubernetes

쿠팡/지마켓 스타일 이커머스 플랫폼 - Tart VM 기반 멀티 클러스터 K8s 환경

## 아키텍처 개요

```
                              ┌─────────────────────────────┐
                              │     Client (Browser/App)     │
                              └──────────────┬──────────────┘
                                             │
                              ┌──────────────▼──────────────┐
                              │      NGINX Ingress Controller│
                              └──────────────┬──────────────┘
                                             │
                              ┌──────────────▼──────────────┐
                              │    Kong API Gateway          │
                              │  (Rate Limit, CORS, Auth)    │
                              └──────────────┬──────────────┘
                                             │
        ┌────────────┬────────┬──────────┬───┴───┬──────────┬──────────┬──────────┐
        │            │        │          │       │          │          │          │
   ┌────▼───┐  ┌─────▼──┐ ┌──▼───┐ ┌────▼──┐ ┌──▼────┐ ┌──▼───┐ ┌───▼──┐ ┌────▼────┐
   │  User  │  │Product │ │Order │ │Payment│ │Delivery│ │Search│ │Review│ │Notification│
   │Service │  │Service │ │Service│ │Service│ │Service │ │Service│ │Service│ │Service  │
   └───┬────┘  └───┬────┘ └──┬───┘ └───┬───┘ └──┬────┘ └──┬───┘ └──┬───┘ └────┬────┘
       │           │         │         │         │         │        │          │
   ┌───▼───────────▼─────────▼─────────▼─────────▼───┐  ┌──▼───┐   │          │
   │              PostgreSQL (서비스별 DB)             │  │  ES  │   │     ┌────▼────┐
   └──────────────────────────────────────────────────┘  └──────┘   │     │RabbitMQ │
                                                                     │     │(Events) │
   ┌──────────────────────────────────────────────────┐              │     └─────────┘
   │              Redis (캐시 + 세션)                  ├──────────────┘
   └──────────────────────────────────────────────────┘
```

## 기술 스택

| 구분 | 기술 | 용도 |
|------|------|------|
| **Backend** | Python 3.12 + FastAPI | 마이크로서비스 API |
| **Database** | PostgreSQL 16 | 영속 데이터 저장 |
| **Cache** | Redis 7 | 세션, 캐시, 장바구니 |
| **Message Queue** | RabbitMQ 4.0 | 비동기 이벤트 (Saga 패턴) |
| **Search** | Elasticsearch 8 + Nori | 한국어 전문 검색 |
| **Container** | Docker | 컨테이너 빌드 |
| **Orchestration** | Kubernetes (kubeadm) | 컨테이너 오케스트레이션 |
| **VM** | Tart (Apple Silicon) | VM 기반 K8s 노드 |
| **CNI** | Cilium + Hubble | 네트워크 정책 + 관측성 |
| **Ingress** | NGINX Ingress + MetalLB | L7 라우팅 + L2 로드밸런서 |
| **API Gateway** | Kong (선택사항) | 레이트 리밋, CORS, 라우팅 (NGINX Ingress로 직접 라우팅 가능) |
| **CI/CD** | GitHub Actions + ArgoCD | CI 빌드 + GitOps 배포 |
| **Registry** | Harbor | 프라이빗 컨테이너 레지스트리 |
| **Monitoring** | Prometheus + Grafana | 메트릭 수집 + 대시보드 |
| **Logging** | Loki + Promtail | 로그 수집 + 검색 |
| **Tracing** | Jaeger + OpenTelemetry | 분산 트레이싱 |
| **Security** | Sealed Secrets, Cilium NP | 시크릿 관리, 네트워크 정책 |

## 클러스터 구성

```
┌─────────────────────────────────────────────────────────────┐
│                    macOS Host (M4 Max 128GB)                 │
│                                                             │
│  ┌──────────────────┐  ┌──────────────────────────────────┐│
│  │  Dev Cluster      │  │  Platform Cluster                ││
│  │  dev-master  (2C/4G) │  │  platform-master  (2C/4G)      ││
│  │  dev-worker1 (2C/8G) │  │  platform-worker1 (3C/12G)     ││
│  └──────────────────┘  │  platform-worker2 (2C/8G)      ││
│                         └──────────────────────────────────┘│
│  ┌──────────────────┐  ┌──────────────────────────────────┐│
│  │  Staging Cluster  │  │  Prod Cluster                    ││
│  │  staging-master   │  │  prod-master   (2C/3G)           ││
│  │  staging-worker1  │  │  prod-worker1  (2C/8G)           ││
│  └──────────────────┘  │  prod-worker2  (2C/8G)           ││
│                         └──────────────────────────────────┘│
└─────────────────────────────────────────────────────────────┘
```

## 빠른 시작

### 사전 요구사항

```bash
# macOS Apple Silicon 필수
brew install tart kubectl helm docker
```

### 1. 인프라 부트스트랩

```bash
# 기존 tart-infra로 VM + K8s 클러스터 구성
cd ../tart-infra
./scripts/install.sh

# 또는 이 프로젝트에서 직접
make setup-cluster ENV=dev
```

### 2. 플랫폼 서비스 배포

```bash
# Platform 클러스터에 Harbor, ArgoCD, 모니터링 설치
make setup-platform
```

### 3. 데이터 레이어 배포

```bash
# PostgreSQL, Redis, RabbitMQ, Elasticsearch 배포
make deploy-data ENV=dev
```

### 4. 서비스 빌드 & 배포

```bash
# 전체 서비스 빌드
make build

# Dev 환경에 배포
make deploy-services ENV=dev

# 또는 특정 서비스만
make build-user-service
make deploy-svc-user-service ENV=dev
```

### 5. 상태 확인

```bash
make status ENV=dev
```

## 프로젝트 구조

```
service_infra/
├── docs/                      # 상세 문서 (재현 가능한 가이드)
│   ├── 00-overview.md         # 전체 아키텍처
│   ├── 01-infrastructure.md   # VM/K8s 설정
│   ├── 02-data-layer.md       # DB/MQ/Cache
│   ├── 03-services.md         # 서비스 개발 가이드
│   ├── 04-deployment.md       # CI/CD 배포
│   ├── 05-monitoring.md       # 모니터링
│   ├── 06-security.md         # 보안 정책
│   ├── 07-troubleshooting.md  # 트러블슈팅
│   └── issues/ISSUE-LOG.md    # 이슈 로그
├── infrastructure/            # K8s 인프라 매니페스트
│   ├── k8s/                   # 네임스페이스, RBAC, NetworkPolicy
│   └── scripts/               # 설치 자동화 스크립트
├── platform/                  # 플랫폼 서비스 (Harbor, ArgoCD, 모니터링)
├── services/                  # 8개 마이크로서비스
│   ├── user-service/          # 회원/인증
│   ├── product-service/       # 상품/재고
│   ├── order-service/         # 주문/장바구니
│   ├── payment-service/       # 결제/환불
│   ├── delivery-service/      # 배송/추적
│   ├── search-service/        # 검색 (Elasticsearch)
│   ├── review-service/        # 리뷰/평점
│   ├── notification-service/  # 알림 (카카오톡 알림톡)
│   └── api-gateway/           # Kong 설정
├── data/                      # 데이터 레이어 Helm values
├── helm/                      # 공통 Helm chart 템플릿
├── environments/              # 환경별 설정 (dev/staging/prod)
├── .github/workflows/         # CI 파이프라인
└── Makefile                   # 빌드/배포 자동화
```

## 주문 흐름 (Order Flow)

```
1. 상품 검색/브라우징  →  search-service / product-service
2. 장바구니 추가       →  order-service (Redis)
3. 주문 생성 (체크아웃) →  order-service (Saga 시작)
4. 결제 처리           →  payment-service → PG사 (Toss/Inicis)
5. 재고 차감           →  product-service
6. 배송 생성           →  delivery-service → 운송사 (CJ/롯데)
7. 배송 추적           →  delivery-service (실시간)
8. 배송 완료           →  order-service (상태 업데이트)
9. 리뷰 작성           →  review-service (구매 인증)
```

## Make 명령어

```bash
make help              # 전체 명령어 목록
make build             # 모든 서비스 Docker 빌드
make push              # Harbor에 이미지 푸시
make lint              # 코드 린트
make test              # 테스트 실행
make helm-lint         # Helm chart 검증
make deploy ENV=dev    # 전체 배포
make status ENV=dev    # 상태 확인
make logs SVC=order-service  # 서비스 로그
make rollback SVC=order-service  # 롤백
```

## 문서 가이드

모든 설정과 운영 과정은 `docs/` 디렉토리에 상세히 문서화되어 있습니다.
문서만 따라하면 처음부터 전체 시스템을 재현할 수 있습니다.

> **처음이신가요?** [초보자를 위한 시작 가이드](docs/GETTING-STARTED.md)부터 읽어보세요.

1. [전체 개요](docs/00-overview.md) - 아키텍처, 설계 결정
2. [인프라 설정](docs/01-infrastructure.md) - VM, K8s 클러스터
3. [데이터 레이어](docs/02-data-layer.md) - DB, MQ, Cache
4. [서비스 개발](docs/03-services.md) - API 명세, 코드 구조
5. [배포 가이드](docs/04-deployment.md) - CI/CD, GitOps
6. [모니터링](docs/05-monitoring.md) - 메트릭, 로그, 트레이싱
7. [보안 정책](docs/06-security.md) - 네트워크, RBAC, 시크릿
8. [트러블슈팅](docs/07-troubleshooting.md) - 문제 해결
9. [이슈 로그](docs/issues/ISSUE-LOG.md) - 개발 과정 이슈

## 관련 프로젝트

- [tart-infra](../tart-infra/) - Tart VM 기반 K8s 인프라 (이 프로젝트의 기반)
