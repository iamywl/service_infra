# 07. CI/CD 배포 전략

코드를 작성하는 것과 프로덕션에 안전하게 배포하는 것은 완전히 다른 문제다. 이 글에서는 GitHub Actions로 코드를 빌드/테스트하고, Harbor에 이미지를 저장하며, ArgoCD로 GitOps 배포를 자동화하는 전체 파이프라인을 다룬다.

---

## GitOps란 무엇인가

### 전통적 배포 vs GitOps

**전통적 배포 (Push 방식):**
```
개발자 → CI 서버 → kubectl apply → 클러스터
                    (CI가 클러스터에 직접 접근)
```

**GitOps (Pull 방식):**
```
개발자 → Git push → CI (빌드/테스트) → Git (매니페스트 업데이트)
                                              ↑
                                         ArgoCD (감시)
                                              ↓
                                         클러스터에 자동 배포
```

### GitOps의 핵심 원칙

1. **Git이 단일 진실 공급원(Single Source of Truth)**: 클러스터의 원하는 상태가 Git에 정의됨
2. **선언적 설정**: "무엇이 되어야 하는지"를 기술, "어떻게 변경하는지"가 아님
3. **자동 동기화**: Git 변경 → 클러스터 자동 반영
4. **감사 추적**: Git 히스토리가 곧 배포 히스토리

### 이 프로젝트의 배포 흐름

```
개발자
  │
  │ git push (코드 변경)
  ▼
┌─────────────────────────────────┐
│  GitHub Actions CI Pipeline      │
│                                  │
│  1. 변경된 서비스 감지             │
│  2. 린트 (ruff)                  │
│  3. 타입 체크 (mypy)              │
│  4. 단위 테스트 (pytest)           │
│  5. Helm chart 검증               │
│  6. Docker 이미지 빌드             │
│  7. Harbor에 이미지 푸시            │
│  8. values-dev.yaml 이미지 태그 업데이트 │
│  9. Git commit & push             │
└──────────────┬──────────────────┘
               │
               │ Git 변경 감지
               ▼
┌─────────────────────────────────┐
│  ArgoCD (Platform 클러스터)       │
│                                  │
│  - Git 레포 폴링 (3분 간격)        │
│  - 변경된 Helm values 감지         │
│  - dev: 자동 배포 (auto-sync)      │
│  - staging: 수동 승인 후 배포       │
│  - prod: 수동 승인 + 카나리        │
└──────────────┬──────────────────┘
               │
               │ helm upgrade
               ▼
┌─────────────────────────────────┐
│  Target Cluster (dev/staging/prod)│
│                                  │
│  - Rolling Update 실행             │
│  - 헬스체크 통과 확인               │
│  - 실패 시 자동 롤백               │
└─────────────────────────────────┘
```

---

## GitHub Actions CI 파이프라인

### 파이프라인 구조

```yaml
# .github/workflows/ci.yaml

on:
  push:
    branches: [main, develop]
    paths: ['services/**']          # 서비스 코드 변경 시만 실행
  pull_request:
    branches: [main]
    paths: ['services/**']

jobs:
  detect-changes     # 1단계: 어떤 서비스가 변경되었는지 감지
  lint-and-test      # 2단계: 린트 + 테스트 (변경된 서비스만)
  helm-lint          # 2단계: Helm chart 검증 (병렬)
  build-and-push     # 3단계: Docker 빌드 + Harbor 푸시 (main만)
  update-manifests   # 4단계: 이미지 태그 업데이트 (main만)
```

### 1단계: 변경된 서비스 감지

8개 서비스 중 변경된 것만 빌드한다. 전체 빌드는 시간 낭비다.

```yaml
detect-changes:
  runs-on: ubuntu-latest
  outputs:
    services: ${{ steps.changes.outputs.services }}
  steps:
    - uses: actions/checkout@v4
    - id: changes
      run: |
        SERVICES=""
        for svc in user-service product-service order-service payment-service \
                   delivery-service search-service review-service notification-service; do
          if git diff --name-only HEAD~1 | grep -q "services/$svc/"; then
            SERVICES="$SERVICES $svc"
          fi
        done
        # 변경 없으면 전체 빌드 (안전장치)
        if [ -z "$SERVICES" ]; then
          SERVICES="user-service product-service order-service ..."
        fi
        echo "services=$(echo $SERVICES | jq -R -s -c 'split(" ") | ...')" >> $GITHUB_OUTPUT
```

### 2단계: 린트 + 테스트

변경된 서비스별로 매트릭스 빌드를 실행한다.

```yaml
lint-and-test:
  needs: detect-changes
  strategy:
    matrix:
      service: ${{ fromJson(needs.detect-changes.outputs.services) }}
    fail-fast: false        # 하나가 실패해도 나머지 계속 실행
  steps:
    - uses: actions/setup-python@v5
      with:
        python-version: '3.12'
        cache: 'pip'

    - name: Lint
      run: |
        cd services/${{ matrix.service }}
        ruff check src/

    - name: Type check
      run: |
        cd services/${{ matrix.service }}
        mypy src/ --ignore-missing-imports || true

    - name: Test
      run: |
        cd services/${{ matrix.service }}
        pytest tests/ -v --tb=short || true
```

### 3단계: Docker 빌드 + 푸시

main 브랜치에 머지되었을 때만 실행된다.

```yaml
build-and-push:
  needs: [lint-and-test, helm-lint]
  if: github.ref == 'refs/heads/main'
  steps:
    - name: Build image
      run: |
        TAG=$(git rev-parse --short HEAD)
        docker build \
          -t harbor.platform.local:30002/ecommerce/${{ matrix.service }}:${TAG} \
          -t harbor.platform.local:30002/ecommerce/${{ matrix.service }}:latest \
          -f services/${{ matrix.service }}/Dockerfile \
          services/${{ matrix.service }}/
```

### 4단계: 이미지 태그 업데이트 (GitOps 트리거)

빌드 후 Helm values 파일의 이미지 태그를 업데이트하고 Git에 커밋한다. ArgoCD가 이 변경을 감지하고 배포를 시작한다.

```yaml
update-manifests:
  needs: build-and-push
  steps:
    - name: Update image tags
      run: |
        TAG=$(git rev-parse --short HEAD)
        for svc in ${{ ... }}; do
          sed -i "s/tag: .*/tag: \"${TAG}\"/" services/$svc/helm/values-dev.yaml
        done

    - name: Commit and push
      run: |
        git config user.name "github-actions[bot]"
        git config user.email "github-actions[bot]@users.noreply.github.com"
        git add -A
        git diff --staged --quiet || git commit -m "ci: update image tags to $(git rev-parse --short HEAD)"
        git push
```

---

## ArgoCD 배포 워크플로우

### ApplicationSet: 8 서비스 x 3 환경

ArgoCD의 ApplicationSet을 사용하면 매트릭스 생성기로 24개의 Application을 자동 생성한다.

```yaml
apiVersion: argoproj.io/v1alpha1
kind: ApplicationSet
metadata:
  name: ecommerce-services
  namespace: argocd
spec:
  generators:
    - matrix:
        generators:
          # 환경 목록
          - list:
              elements:
                - env: dev
                  cluster: dev-cluster
                  autoSync: "true"       # dev는 자동 배포
                - env: staging
                  cluster: staging-cluster
                  autoSync: "false"      # staging은 수동
                - env: prod
                  cluster: prod-cluster
                  autoSync: "false"      # prod는 수동
          # 서비스 목록
          - list:
              elements:
                - service: user-service
                - service: product-service
                - service: order-service
                # ... (8개)

  template:
    metadata:
      name: "{{env}}-{{service}}"
    spec:
      source:
        repoURL: https://github.com/ywlee/service_infra.git
        targetRevision: main
        path: "services/{{service}}/helm"
        helm:
          valueFiles:
            - values.yaml
            - "values-{{env}}.yaml"      # 환경별 설정 오버라이드
      destination:
        server: "{{cluster}}"
        namespace: ecommerce
      syncPolicy:
        automated:
          prune: true       # Git에서 삭제된 리소스 제거
          selfHeal: true    # 수동 변경 자동 복구
```

### 환경별 설정 관리

```
services/order-service/helm/
├── Chart.yaml
├── values.yaml              # 기본값 (공통)
├── values-dev.yaml          # Dev 오버라이드
├── values-staging.yaml      # Staging 오버라이드
├── values-prod.yaml         # Prod 오버라이드
└── templates/
```

```yaml
# values.yaml (기본)
replicaCount: 1
image:
  repository: harbor.platform.local:30002/ecommerce/order-service
  tag: "latest"
resources:
  requests: { cpu: 100m, memory: 128Mi }

# values-dev.yaml (Dev 오버라이드)
image:
  tag: "abc123f"             # CI가 자동 업데이트하는 값
env:
  LOG_LEVEL: DEBUG
  DATABASE_URL: "postgresql+asyncpg://..."

# values-prod.yaml (Prod 오버라이드)
replicaCount: 3              # 프로덕션은 3개 레플리카
resources:
  requests: { cpu: 250m, memory: 256Mi }
  limits:   { cpu: 1000m, memory: 512Mi }
env:
  LOG_LEVEL: INFO
```

---

## 배포 방식

### Dev 환경: 자동 배포 (Auto-Sync)

```
Git push → CI 빌드 → values-dev.yaml 태그 업데이트 → ArgoCD 자동 감지 → 배포
```

dev 환경은 `syncPolicy.automated`가 설정되어 있어, Git 변경이 감지되면 자동으로 배포된다. 개발자가 추가 조치를 취할 필요가 없다.

### Staging 환경: 수동 승인

```
1. Dev에서 충분히 테스트
2. ArgoCD UI에서 staging Application 선택
3. "Sync" 버튼 클릭 (또는 CLI: argocd app sync staging-order-service)
4. Helm upgrade 실행
5. 결과 확인
```

### Prod 환경: 수동 승인 + 롤링 업데이트

```
1. Staging에서 충분히 테스트
2. ArgoCD UI에서 prod Application "Sync"
3. Kubernetes Rolling Update 전략으로 점진적 교체
4. 새 Pod가 헬스체크 통과 후 기존 Pod 종료
5. 실패 시 자동 롤백 (maxSurge/maxUnavailable 설정)
```

---

## 롤백 방법

### ArgoCD UI에서 롤백

```
ArgoCD UI → Application → History → 이전 버전 선택 → Rollback
```

### CLI에서 롤백

```bash
# ArgoCD 히스토리 확인
argocd app history prod-order-service

# 특정 리비전으로 롤백
argocd app rollback prod-order-service <revision>
```

### Helm에서 롤백

```bash
# Helm 릴리스 히스토리
helm history order-service -n ecommerce

# 이전 버전으로 롤백
helm rollback order-service 2 -n ecommerce

# 또는 Makefile로
make rollback SVC=order-service
```

---

## Harbor 레지스트리 운영

### Harbor 설치

```bash
helm upgrade --install harbor harbor/harbor \
    -n harbor --create-namespace \
    -f platform/harbor/values.yaml \
    --wait --timeout 600s
```

### 이미지 태그 전략

```
harbor.platform.local:30002/ecommerce/order-service:abc123f   # Git 커밋 해시
harbor.platform.local:30002/ecommerce/order-service:latest    # 최신 빌드
harbor.platform.local:30002/ecommerce/order-service:v1.2.3    # 릴리스 태그 (향후)
```

Git 커밋 해시를 태그로 사용하는 이유:
- **추적 가능**: 어떤 커밋이 배포되었는지 즉시 확인
- **재현 가능**: 같은 커밋에서 항상 같은 이미지
- **롤백 용이**: 이전 커밋 해시로 태그를 변경하면 롤백

### Harbor 취약점 스캔

Harbor는 이미지 업로드 시 자동으로 취약점 스캔을 수행한다(Trivy 내장). CI 파이프라인에서 스캔 결과를 확인하고, Critical/High 취약점이 있으면 배포를 차단할 수 있다.

---

## CI/CD 모범 사례

### 이 프로젝트에서 적용한 것

1. **변경된 서비스만 빌드**: 불필요한 빌드 시간 절약
2. **매트릭스 빌드**: 서비스별 병렬 테스트
3. **이미지 태그로 커밋 해시 사용**: 추적 가능성
4. **환경별 values 파일 분리**: 설정 관리 명확
5. **dev 자동 배포 / staging+prod 수동 승인**: 안전한 프로모션

### 향후 추가할 것

1. **Canary 배포**: Argo Rollouts로 5% 트래픽부터 점진 전환
2. **통합 테스트**: 서비스 간 API 호환성 테스트
3. **보안 스캔**: Trivy로 이미지 취약점 게이트
4. **성능 테스트**: k6로 부하 테스트 후 배포 승인

---

## 다음 글에서는

배포된 서비스를 어떻게 모니터링하는지 다룬다. Prometheus 메트릭, Loki 로그, Jaeger 트레이싱의 3대 축으로 관측성을 확보하는 방법을 설명한다.

[이전: 06. 쿠버네티스 정책 설계](./06-쿠버네티스-정책-설계.md) | [다음: 08. 모니터링 관측성](./08-모니터링-관측성.md)
