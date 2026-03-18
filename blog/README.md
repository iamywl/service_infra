# 이커머스 플랫폼 구축기 - 블로그 시리즈

Apple Silicon Mac 한 대에서 클라우드 비용 없이, 8개 마이크로서비스 + Kubernetes 인프라를 처음부터 설계하고 구축한 과정을 기록한 시리즈다.

---

## 시리즈 목차

| # | 제목 | 핵심 내용 | 예상 읽기 시간 |
|---|------|----------|--------------|
| 01 | [프로젝트 소개 및 아키텍처](./01-프로젝트-소개-및-아키텍처.md) | 전체 아키텍처, 서비스 분리 기준, 통신 설계 | 15분 |
| 02 | [기술 스택 선택 이유](./02-기술-스택-선택-이유.md) | 13가지 기술의 선택 근거와 대안 비교 | 20분 |
| 03 | [인프라 구축 가이드](./03-인프라-구축-가이드.md) | VM 생성, kubeadm, Cilium, MetalLB 설치 | 25분 |
| 04 | [데이터 레이어 구축](./04-데이터-레이어-구축.md) | PostgreSQL, Redis, RabbitMQ, Elasticsearch 구성 | 25분 |
| 05 | [마이크로서비스 구현 상세](./05-마이크로서비스-구현-상세.md) | Saga 패턴, JWT 인증, 재고 동시성, 한국어 검색 | 30분 |
| 06 | [쿠버네티스 정책 설계](./06-쿠버네티스-정책-설계.md) | NetworkPolicy, RBAC, PSS, Sealed Secrets | 20분 |
| 07 | [CI/CD 배포 전략](./07-CICD-배포-전략.md) | GitHub Actions, ArgoCD GitOps, Harbor | 20분 |
| 08 | [모니터링 관측성](./08-모니터링-관측성.md) | Prometheus, Loki, Jaeger 3대 축 | 25분 |
| 09 | [운영 이슈 트러블슈팅](./09-운영-이슈-트러블슈팅.md) | 실제 겪은 10가지 장애와 해결 과정 | 20분 |
| 10 | [확장 과제 및 다음 단계](./10-확장-과제-및-다음-단계.md) | 한계점 분석, 프로덕션 로드맵, 학습 경로 | 15분 |

---

## 각 글 요약

### 01. 프로젝트 소개 및 아키텍처

이 프로젝트를 시작한 이유와 전체 시스템 아키텍처를 설명한다. 8개 마이크로서비스(user, product, order, payment, delivery, search, review, notification)의 책임 범위, DDD 바운디드 컨텍스트 기반 서비스 분리 기준, 동기/비동기 통신 설계, 그리고 주문 생성부터 배송 완료까지의 전체 흐름을 다룬다.

### 02. 기술 스택 선택 이유

FastAPI, PostgreSQL, RabbitMQ, Elasticsearch+Nori, Redis, Kong, Cilium, kubeadm, VM 가상화 도구, ArgoCD, Loki, Sealed Secrets, Bitnami Charts 등 13가지 기술을 선택한 이유를 설명한다. 각 기술마다 "왜 이것을 선택했는가", "대안은 무엇이 있었는가", "트레이드오프는 무엇인가"를 정리했다.

### 03. 인프라 구축 가이드

Apple Silicon Mac(M4 Max 128GB)에서 VM 가상화 도구(Tart, UTM, Multipass 등)로 ARM64 VM을 생성하고, containerd + kubeadm으로 Kubernetes 클러스터 4개(dev, platform, staging, prod)를 부트스트랩하는 전체 과정을 다룬다. Cilium CNI 설치, MetalLB L2 모드 구성, 네임스페이스/RBAC/NetworkPolicy 적용까지 명령어 수준으로 재현 가능하게 기술했다.

### 04. 데이터 레이어 구축

PostgreSQL 16에 7개 데이터베이스를 분리 구성하고(Database per Service), Redis를 캐시/세션/장바구니/인기검색어 용도로 활용하며, RabbitMQ의 Topic Exchange + Dead Letter Queue 토폴로지를 설계하고, Elasticsearch에 Nori 한국어 형태소 분석기를 적용하는 과정을 담았다. 각 데이터 저장소의 ERD, 스키마, 설정 파일을 포함한다.

### 05. 마이크로서비스 구현 상세

8개 서비스의 핵심 구현을 깊이 있게 다룬다. JWT 인증(Access Token 30분 + Refresh Token 7일), SELECT FOR UPDATE 기반 재고 동시성 제어, Saga 오케스트레이션 패턴의 보상 트랜잭션, 결제 멱등성 + 복식부기 원장, 배송 추적 상태 머신, Nori 형태소 분석 기반 한국어 검색, 구매 인증 리뷰, 이벤트 기반 알림 등을 코드와 함께 설명한다.

### 06. 쿠버네티스 정책 설계

제로 트러스트 네트워킹(CiliumNetworkPolicy), 최소 권한 RBAC(서비스별 Role + resourceNames 제한), Pod Security Standards restricted 프로파일, Sealed Secrets를 활용한 GitOps 호환 시크릿 관리, 그리고 HPA 기반 오토스케일링 설정을 다룬다. 8개 서비스 간 허용/차단 매트릭스를 시각화했다.

### 07. CI/CD 배포 전략

GitOps 원칙과 Push vs Pull 배포 방식의 차이를 설명하고, GitHub Actions CI 파이프라인(변경 감지 → 린트/테스트 → Docker 빌드 → Harbor 푸시 → values 태그 업데이트)의 4단계를 상세히 다룬다. ArgoCD ApplicationSet으로 8서비스 x 3환경 = 24개 Application을 매트릭스 생성하고, 환경별 배포 전략(dev 자동/staging 수동/prod 수동+롤링)을 설명한다.

### 08. 모니터링 관측성

관측성의 3대 축인 메트릭(Prometheus + Grafana), 로그(Loki + Promtail + structlog), 트레이싱(Jaeger + OpenTelemetry)을 통합 구축하는 과정을 다룬다. Grafana KPI 대시보드의 PromQL 쿼리, LogQL 로그 검색 패턴, 분산 트레이싱으로 서비스 간 호출 추적, Alertmanager 알림 규칙 설정을 포함한다.

### 09. 운영 이슈 트러블슈팅

실제 구축 과정에서 겪은 10가지 장애와 해결 과정을 기록했다. ARM64 이미지 호환성, cgroup v2 설정, VM 네트워킹(DNS/브릿지/방화벽), RabbitMQ 메모리 초과, PostgreSQL WAL 디스크 부족, Helm 차트 충돌, Saga 보상 실패, ES Nori 버전 불일치, PSS 위반 Pod 차단, FastAPI DB 커넥션 시작 오류 등 각각의 증상, 원인 분석, 해결 방법을 정리했다.

### 10. 확장 과제 및 다음 단계

현재 아키텍처의 7가지 한계점(프론트엔드 부재, PG사 시뮬레이션, 단일 인스턴스 데이터 레이어, 성능 테스트 미실시, 보안 강화, Circuit Breaker 미구현, 이벤트 유실 가능성)을 분석하고, 프로덕션에 가까워지기 위한 확장 과제와 4단계 학습 로드맵을 제시한다.

---

## 추천 읽기 순서

### 전체를 처음부터 따라가고 싶다면

순서대로 01번부터 10번까지 읽는 것을 추천한다. 각 글이 이전 글의 내용을 기반으로 작성되었다.

```
01 → 02 → 03 → 04 → 05 → 06 → 07 → 08 → 09 → 10
```

### 관심 분야별 선택 읽기

**"아키텍처와 설계를 알고 싶다"**
```
01 (아키텍처) → 02 (기술 선택) → 05 (서비스 구현)
```

**"인프라를 직접 구축하고 싶다"**
```
03 (인프라 구축) → 04 (데이터 레이어) → 06 (정책 설계)
```

**"DevOps/운영에 관심 있다"**
```
07 (CI/CD) → 08 (모니터링) → 09 (트러블슈팅)
```

**"마이크로서비스 패턴을 공부하고 싶다"**
```
01 (아키텍처) → 05 (Saga, 이벤트) → 04 (데이터 분리) → 10 (Outbox, CQRS)
```

**"쿠버네티스 보안을 강화하고 싶다"**
```
06 (NetworkPolicy, RBAC, PSS) → 03 (클러스터 구축) → 09 (트러블슈팅)
```

---

## 프로젝트 정보

| 항목 | 내용 |
|------|------|
| 하드웨어 | Apple Silicon M4 Max, 128GB RAM |
| VM | VM 가상화 도구 (Tart, UTM, Multipass 등) |
| 클러스터 | kubeadm x 4 (dev, platform, staging, prod) |
| 서비스 수 | FastAPI 마이크로서비스 8개 |
| 언어 | Python 3.12 |
| 데이터 레이어 | PostgreSQL 16, Redis 7, RabbitMQ 4.0, Elasticsearch 8 |
| CNI | Cilium (eBPF, kube-proxy 대체) |
| 배포 | ArgoCD + GitHub Actions + Harbor |
| 모니터링 | Prometheus + Grafana + Loki + Jaeger |
| 클라우드 비용 | 0원 (전체 로컬 구동) |

---

## 디렉토리 구조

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
│   │   ├── network-policies/
│   │   ├── rbac/
│   │   ├── pod-security/
│   │   └── ingress/
│   └── scripts/                 # 클러스터/데이터 레이어 셋업 스크립트
├── data/                        # 데이터 레이어 Helm values + 초기화 파일
│   ├── postgresql/
│   ├── redis/
│   ├── rabbitmq/
│   └── elasticsearch/
├── platform/                    # 플랫폼 서비스 (ArgoCD, 모니터링, Harbor)
│   ├── argocd/
│   ├── monitoring/
│   └── harbor/
├── .github/workflows/           # CI 파이프라인
├── blog/                        # 이 블로그 시리즈
└── Makefile                     # 빌드/배포 자동화
```

---

## 피드백

이 시리즈에 대한 질문이나 피드백은 GitHub Issues로 남겨주세요.
