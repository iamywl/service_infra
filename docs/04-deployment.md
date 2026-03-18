# 04. 배포 전략

## 1. Harbor 컨테이너 레지스트리 설정

### 1.1 Harbor 설치

```bash
# Harbor Helm 저장소 추가
helm repo add harbor https://helm.goharbor.io
helm repo update

# Harbor values 파일 생성
cat > /Users/ywlee/sideproejct/service_infra/platform/harbor/values.yaml << 'EOF'
expose:
  type: nodePort
  tls:
    enabled: false
  nodePort:
    ports:
      http:
        nodePort: 30443

externalURL: http://harbor.ecommerce.local:30443

persistence:
  enabled: true
  persistentVolumeClaim:
    registry:
      size: 20Gi
    database:
      size: 5Gi
    redis:
      size: 2Gi

harborAdminPassword: "Harbor12345"

# 리소스 제한 (VM 환경 최적화)
registry:
  resources:
    requests:
      cpu: 100m
      memory: 256Mi
    limits:
      cpu: 500m
      memory: 1Gi

core:
  resources:
    requests:
      cpu: 100m
      memory: 256Mi

portal:
  resources:
    requests:
      cpu: 50m
      memory: 128Mi

database:
  internal:
    resources:
      requests:
        cpu: 100m
        memory: 256Mi

# 이미지 스캔 활성화
trivy:
  enabled: true
  resources:
    requests:
      cpu: 100m
      memory: 256Mi
    limits:
      cpu: 500m
      memory: 1Gi
EOF

# Harbor 설치
helm install harbor harbor/harbor \
  --kubeconfig kubeconfig/platform.yaml \
  --namespace registry \
  --create-namespace \
  -f /Users/ywlee/sideproejct/service_infra/platform/harbor/values.yaml

# 설치 확인
kubectl --kubeconfig kubeconfig/platform.yaml -n registry get pods
```

### 1.2 Harbor 프로젝트 생성

```bash
HARBOR_URL="http://$(tart ip platform-worker2):30443"

# 이커머스 프로젝트 생성
curl -X POST "${HARBOR_URL}/api/v2.0/projects" \
  -H "Content-Type: application/json" \
  -u "admin:Harbor12345" \
  -d '{
    "project_name": "ecommerce",
    "metadata": {
      "public": "false",
      "auto_scan": "true"
    },
    "storage_limit": -1
  }'
```

### 1.3 각 클러스터에서 Harbor 접근 설정

```bash
# containerd에서 insecure registry 설정 (모든 워커 노드)
HARBOR_IP=$(tart ip platform-worker2)

for node in dev-worker1 staging-worker1 prod-worker1 prod-worker2; do
  NODE_IP=$(tart ip $node)
  sshpass -p admin ssh admin@$NODE_IP << REMOTE
    # containerd의 registry config 추가
    sudo mkdir -p /etc/containerd/certs.d/${HARBOR_IP}:30443
    cat <<TOML | sudo tee /etc/containerd/certs.d/${HARBOR_IP}:30443/hosts.toml
server = "http://${HARBOR_IP}:30443"

[host."http://${HARBOR_IP}:30443"]
  capabilities = ["pull", "resolve", "push"]
  skip_verify = true
TOML

    sudo systemctl restart containerd
REMOTE
done

# 각 클러스터에 imagePullSecret 생성
for cluster in dev staging prod; do
  kubectl --kubeconfig kubeconfig/${cluster}.yaml -n ecommerce \
    create secret docker-registry harbor-cred \
    --docker-server=${HARBOR_IP}:30443 \
    --docker-username=admin \
    --docker-password=Harbor12345
done
```

---

## 2. ArgoCD GitOps 워크플로우

### 2.1 ArgoCD 접속 정보

```bash
# ArgoCD 비밀번호 확인
kubectl --kubeconfig kubeconfig/platform.yaml \
  -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d && echo

# ArgoCD UI 접속
open http://$(tart ip platform-worker1):30800
# 계정: admin / <위에서 확인한 비밀번호>
```

### 2.2 ArgoCD CLI 설치 및 로그인

```bash
# CLI 설치
brew install argocd

# 로그인
ARGOCD_SERVER="$(tart ip platform-worker1):30800"
ARGOCD_PASS=$(kubectl --kubeconfig kubeconfig/platform.yaml \
  -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d)

argocd login $ARGOCD_SERVER --username admin --password $ARGOCD_PASS --insecure
```

### 2.3 대상 클러스터 등록

```bash
# dev 클러스터 등록
argocd cluster add kubernetes-admin@kubernetes \
  --kubeconfig kubeconfig/dev.yaml \
  --name dev-cluster

# staging 클러스터 등록
argocd cluster add kubernetes-admin@kubernetes \
  --kubeconfig kubeconfig/staging.yaml \
  --name staging-cluster

# prod 클러스터 등록
argocd cluster add kubernetes-admin@kubernetes \
  --kubeconfig kubeconfig/prod.yaml \
  --name prod-cluster
```

### 2.4 Git 저장소 등록

```bash
# 프라이빗 저장소 등록
argocd repo add https://github.com/<your-org>/service_infra.git \
  --username <github-username> \
  --password <github-pat>
```

### 2.5 ArgoCD Application 정의

#### 개별 서비스 Application

```yaml
# platform/argocd/applications/user-service-dev.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: user-service-dev
  namespace: argocd
  labels:
    app.kubernetes.io/part-of: ecommerce
    env: dev
spec:
  project: default
  source:
    repoURL: https://github.com/<your-org>/service_infra.git
    targetRevision: develop
    path: helm/ecommerce-service
    helm:
      valueFiles:
        - ../../environments/dev/user-service-values.yaml
      parameters:
        - name: service.name
          value: user-service
        - name: service.port
          value: "8001"
        - name: image.repository
          value: harbor.ecommerce.local:30443/ecommerce/user-service
        - name: image.tag
          value: "1.0.0"
  destination:
    name: dev-cluster
    namespace: ecommerce
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
    syncOptions:
      - CreateNamespace=true
      - ApplyOutOfSyncOnly=true
    retry:
      limit: 3
      backoff:
        duration: 5s
        factor: 2
        maxDuration: 3m
```

#### App of Apps 패턴 (전체 서비스 관리)

```yaml
# platform/argocd/app-of-apps-dev.yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata:
  name: ecommerce-dev
  namespace: argocd
spec:
  project: default
  source:
    repoURL: https://github.com/<your-org>/service_infra.git
    targetRevision: develop
    path: platform/argocd/applications
    directory:
      recurse: true
      include: "*-dev.yaml"
  destination:
    server: https://kubernetes.default.svc
    namespace: argocd
  syncPolicy:
    automated:
      prune: true
      selfHeal: true
```

### 2.6 GitOps 워크플로우

```
개발자 → Git Push (feature branch)
         │
         ▼
    GitHub PR → Code Review → Merge to develop
         │
         ▼
    ArgoCD 자동 감지 (Auto Sync)
         │
         ▼
    dev 클러스터 배포
         │
         ▼
    테스트 통과 → Merge to staging branch
         │
         ▼
    ArgoCD 자동 감지 → staging 클러스터 배포
         │
         ▼
    QA 검증 통과 → Merge to main branch
         │
         ▼
    ArgoCD 수동 Sync → prod 클러스터 배포
```

---

## 3. Helm Chart 구조

### 3.1 공통 Helm Chart 구조

```
helm/ecommerce-service/
├── Chart.yaml
├── values.yaml                  ← 기본값
├── templates/
│   ├── _helpers.tpl             ← 공통 헬퍼 템플릿
│   ├── deployment.yaml          ← Deployment
│   ├── service.yaml             ← Service (ClusterIP)
│   ├── configmap.yaml           ← ConfigMap (환경 변수)
│   ├── secret.yaml              ← Secret (DB 비밀번호 등)
│   ├── hpa.yaml                 ← HPA 설정
│   ├── pdb.yaml                 ← PodDisruptionBudget
│   ├── ingress.yaml             ← Ingress 규칙
│   └── serviceaccount.yaml      ← ServiceAccount
└── charts/                      ← 의존 차트
```

### 3.2 Chart.yaml

```yaml
# helm/ecommerce-service/Chart.yaml
apiVersion: v2
name: ecommerce-service
description: 이커머스 마이크로서비스 공통 Helm Chart
type: application
version: 1.0.0
appVersion: "1.0.0"
```

### 3.3 values.yaml (기본값)

```yaml
# helm/ecommerce-service/values.yaml

# 서비스 설정
service:
  name: ""        # user-service, product-service 등
  port: 8001
  type: ClusterIP

# 이미지 설정
image:
  repository: harbor.ecommerce.local:30443/ecommerce/user-service
  tag: "1.0.0"
  pullPolicy: IfNotPresent

imagePullSecrets:
  - name: harbor-cred

# 레플리카 설정
replicaCount: 2

# 리소스 제한
resources:
  requests:
    cpu: 100m
    memory: 256Mi
  limits:
    cpu: 500m
    memory: 512Mi

# HPA 설정
autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 5
  targetCPUUtilizationPercentage: 70
  targetMemoryUtilizationPercentage: 80

# PDB 설정
pdb:
  enabled: true
  minAvailable: 1

# 프로브 설정
livenessProbe:
  httpGet:
    path: /health
    port: http
  initialDelaySeconds: 15
  periodSeconds: 10
  failureThreshold: 3

readinessProbe:
  httpGet:
    path: /ready
    port: http
  initialDelaySeconds: 10
  periodSeconds: 5
  failureThreshold: 3

# 환경 변수 (ConfigMap에서 주입)
env:
  LOG_LEVEL: "INFO"
  LOG_FORMAT: "json"

# 시크릿 (Secret에서 주입)
secrets:
  DATABASE_URL: ""
  REDIS_URL: ""
  RABBITMQ_URL: ""
  JWT_SECRET_KEY: ""

# Pod 스케줄링
nodeSelector: {}
tolerations: []
affinity:
  podAntiAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        podAffinityTerm:
          labelSelector:
            matchExpressions:
              - key: app
                operator: In
                values:
                  - "{{ .Values.service.name }}"
          topologyKey: kubernetes.io/hostname
```

### 3.4 Deployment 템플릿

```yaml
# helm/ecommerce-service/templates/deployment.yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ .Values.service.name }}
  labels:
    app: {{ .Values.service.name }}
    app.kubernetes.io/part-of: ecommerce
spec:
  replicas: {{ .Values.replicaCount }}
  selector:
    matchLabels:
      app: {{ .Values.service.name }}
  strategy:
    type: RollingUpdate
    rollingUpdate:
      maxSurge: 1
      maxUnavailable: 0
  template:
    metadata:
      labels:
        app: {{ .Values.service.name }}
        version: {{ .Values.image.tag | quote }}
      annotations:
        prometheus.io/scrape: "true"
        prometheus.io/port: {{ .Values.service.port | quote }}
        prometheus.io/path: "/metrics"
    spec:
      serviceAccountName: {{ .Values.service.name }}
      imagePullSecrets:
        {{- toYaml .Values.imagePullSecrets | nindent 8 }}
      containers:
        - name: {{ .Values.service.name }}
          image: "{{ .Values.image.repository }}:{{ .Values.image.tag }}"
          imagePullPolicy: {{ .Values.image.pullPolicy }}
          ports:
            - name: http
              containerPort: {{ .Values.service.port }}
              protocol: TCP
          envFrom:
            - configMapRef:
                name: {{ .Values.service.name }}-config
            - secretRef:
                name: {{ .Values.service.name }}-secret
          resources:
            {{- toYaml .Values.resources | nindent 12 }}
          livenessProbe:
            {{- toYaml .Values.livenessProbe | nindent 12 }}
          readinessProbe:
            {{- toYaml .Values.readinessProbe | nindent 12 }}
      {{- with .Values.nodeSelector }}
      nodeSelector:
        {{- toYaml . | nindent 8 }}
      {{- end }}
      {{- with .Values.affinity }}
      affinity:
        {{- toYaml . | nindent 8 }}
      {{- end }}
```

---

## 4. 환경별 배포 절차

### 4.1 환경별 values 파일

#### dev 환경

```yaml
# environments/dev/user-service-values.yaml
replicaCount: 1

resources:
  requests:
    cpu: 50m
    memory: 128Mi
  limits:
    cpu: 250m
    memory: 256Mi

autoscaling:
  enabled: false

env:
  LOG_LEVEL: "DEBUG"
  DEBUG: "true"

secrets:
  DATABASE_URL: "postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/user_db"
  REDIS_URL: "redis://:changeme-redis@redis-master.ecommerce-data.svc.cluster.local:6379/0"
  RABBITMQ_URL: "amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq.ecommerce-data.svc.cluster.local:5672/"
```

#### staging 환경

```yaml
# environments/staging/user-service-values.yaml
replicaCount: 2

resources:
  requests:
    cpu: 100m
    memory: 256Mi
  limits:
    cpu: 500m
    memory: 512Mi

autoscaling:
  enabled: true
  minReplicas: 2
  maxReplicas: 4
  targetCPUUtilizationPercentage: 70

env:
  LOG_LEVEL: "INFO"
  DEBUG: "false"
```

#### prod 환경

```yaml
# environments/prod/user-service-values.yaml
replicaCount: 3

resources:
  requests:
    cpu: 200m
    memory: 512Mi
  limits:
    cpu: 1000m
    memory: 1Gi

autoscaling:
  enabled: true
  minReplicas: 3
  maxReplicas: 10
  targetCPUUtilizationPercentage: 60

pdb:
  enabled: true
  minAvailable: 2

env:
  LOG_LEVEL: "WARNING"
  DEBUG: "false"
```

### 4.2 배포 절차

#### dev 배포 (자동)

```bash
# Git push로 자동 배포 트리거
git checkout develop
git add .
git commit -m "feat: user-service 회원가입 API 추가"
git push origin develop

# ArgoCD가 자동으로 감지하여 dev 클러스터에 배포
# 배포 상태 확인
argocd app get user-service-dev
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pods -l app=user-service
```

#### staging 배포 (수동 승인)

```bash
# develop -> staging 브랜치 머지
git checkout staging
git merge develop
git push origin staging

# ArgoCD에서 수동 동기화
argocd app sync user-service-staging

# 배포 상태 확인
argocd app wait user-service-staging --health --timeout 300
kubectl --kubeconfig kubeconfig/staging.yaml -n ecommerce get pods -l app=user-service
```

#### prod 배포 (수동, Canary)

```bash
# staging -> main 브랜치 머지
git checkout main
git merge staging
git push origin main

# prod는 수동 Sync만 허용
argocd app sync user-service-prod

# Rollout 상태 확인
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  rollout status deployment/user-service --timeout=300s
```

### 4.3 Helm을 이용한 수동 배포

```bash
# dev 환경 수동 배포
helm upgrade --install user-service ./helm/ecommerce-service \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce \
  -f environments/dev/user-service-values.yaml \
  --set service.name=user-service \
  --set service.port=8001 \
  --set image.repository=harbor.ecommerce.local:30443/ecommerce/user-service \
  --set image.tag=1.0.0

# 전체 서비스 일괄 배포
SERVICES="user:8001 product:8002 order:8003 payment:8004 delivery:8005 search:8006 review:8007 notification:8008"

for svc_port in $SERVICES; do
  SVC=$(echo $svc_port | cut -d: -f1)
  PORT=$(echo $svc_port | cut -d: -f2)

  helm upgrade --install ${SVC}-service ./helm/ecommerce-service \
    --kubeconfig kubeconfig/dev.yaml \
    --namespace ecommerce \
    -f environments/dev/${SVC}-service-values.yaml \
    --set service.name=${SVC}-service \
    --set service.port=$PORT \
    --set image.repository=harbor.ecommerce.local:30443/ecommerce/${SVC}-service \
    --set image.tag=1.0.0
done
```

---

## 5. 롤백 절차

### 5.1 ArgoCD를 이용한 롤백

```bash
# 배포 이력 확인
argocd app history user-service-prod

# 특정 리비전으로 롤백
argocd app rollback user-service-prod <REVISION_NUMBER>

# 또는 이전 Git 커밋으로 되돌리기
git revert HEAD
git push origin main
# ArgoCD가 자동으로 이전 상태로 동기화
```

### 5.2 Helm을 이용한 롤백

```bash
# 배포 이력 확인
helm --kubeconfig kubeconfig/prod.yaml -n ecommerce history user-service

# 이전 버전으로 롤백
helm --kubeconfig kubeconfig/prod.yaml -n ecommerce rollback user-service 1

# 특정 리비전으로 롤백
helm --kubeconfig kubeconfig/prod.yaml -n ecommerce rollback user-service <REVISION>
```

### 5.3 kubectl을 이용한 긴급 롤백

```bash
# Deployment 롤백 (이전 ReplicaSet으로)
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  rollout undo deployment/user-service

# 특정 리비전으로 롤백
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  rollout undo deployment/user-service --to-revision=2

# 롤백 상태 확인
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  rollout status deployment/user-service

# 리비전 이력 확인
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  rollout history deployment/user-service
```

### 5.4 데이터베이스 롤백

```bash
# Alembic 마이그레이션 롤백
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  exec -it deployment/user-service -- alembic downgrade -1

# 특정 리비전으로 롤백
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  exec -it deployment/user-service -- alembic downgrade <revision_id>
```

---

## 6. Canary 배포

> **참고**: Canary 배포는 Istio Service Mesh가 설치된 경우에만 사용 가능하다. Istio 미설치 환경에서는 kubectl rollout 또는 ArgoCD Rollouts를 활용한다.

### 6.1 Istio VirtualService를 이용한 Canary

```yaml
# Canary Deployment 생성
apiVersion: apps/v1
kind: Deployment
metadata:
  name: user-service-canary
  namespace: ecommerce
  labels:
    app: user-service
    version: canary
spec:
  replicas: 1
  selector:
    matchLabels:
      app: user-service
      version: canary
  template:
    metadata:
      labels:
        app: user-service
        version: canary
    spec:
      containers:
      - name: user-service
        image: harbor.ecommerce.local:30443/ecommerce/user-service:1.1.0  # 새 버전
        ports:
        - containerPort: 8001
---
# 트래픽 분할 규칙
apiVersion: networking.istio.io/v1beta1
kind: VirtualService
metadata:
  name: user-service-vs
  namespace: ecommerce
spec:
  hosts:
  - user-service
  http:
  - route:
    - destination:
        host: user-service
        subset: stable
      weight: 90        # 기존 버전 90%
    - destination:
        host: user-service
        subset: canary
      weight: 10        # 새 버전 10%
---
apiVersion: networking.istio.io/v1beta1
kind: DestinationRule
metadata:
  name: user-service-dr
  namespace: ecommerce
spec:
  host: user-service
  subsets:
  - name: stable
    labels:
      version: stable
  - name: canary
    labels:
      version: canary
```

### 6.2 Canary 배포 단계

```bash
# 1단계: Canary 배포 (10% 트래픽)
kubectl --kubeconfig kubeconfig/prod.yaml apply -f canary-10.yaml

# 2단계: 메트릭 확인 (5분 대기)
# Grafana에서 Canary 에러율, 레이턴시 확인
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  get pods -l app=user-service -o wide

# 3단계: 문제 없으면 50%로 확장
kubectl --kubeconfig kubeconfig/prod.yaml apply -f canary-50.yaml

# 4단계: 최종 확인 후 100% 전환
kubectl --kubeconfig kubeconfig/prod.yaml apply -f canary-100.yaml

# 5단계: 이전 버전 정리
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  delete deployment user-service-canary
```

### 6.3 Canary 실패 시 롤백

```bash
# Canary 즉시 중단 및 롤백
kubectl --kubeconfig kubeconfig/prod.yaml apply -f - << 'EOF'
apiVersion: networking.istio.io/v1beta1
kind: VirtualService
metadata:
  name: user-service-vs
  namespace: ecommerce
spec:
  hosts:
  - user-service
  http:
  - route:
    - destination:
        host: user-service
        subset: stable
      weight: 100       # 100% 기존 버전으로 복원
EOF

# Canary Deployment 삭제
kubectl --kubeconfig kubeconfig/prod.yaml -n ecommerce \
  delete deployment user-service-canary
```
