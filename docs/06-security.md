# 06. 보안

## 1. NetworkPolicy (Cilium)

### 1.1 기본 정책: Default Deny

모든 네임스페이스에 기본 차단 정책을 적용하고, 필요한 통신만 화이트리스트로 허용한다.

```yaml
# infrastructure/k8s/network-policies/default-deny.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: default-deny-all
  namespace: ecommerce
spec:
  endpointSelector: {}
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: kube-system
        k8s-app: kube-dns
  egress:
  - toEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: kube-system
        k8s-app: kube-dns
    toPorts:
    - ports:
      - port: "53"
        protocol: UDP
      - port: "53"
        protocol: TCP
```

```bash
# Default Deny 적용
kubectl --kubeconfig kubeconfig/dev.yaml apply -f \
  infrastructure/k8s/network-policies/default-deny.yaml
```

### 1.2 서비스별 네트워크 정책

#### API Gateway -> 모든 서비스 (Ingress에서 들어오는 트래픽)

```yaml
# infrastructure/k8s/network-policies/allow-ingress-to-services.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-ingress-to-services
  namespace: ecommerce
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/part-of: ecommerce
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: ingress-nginx
        app.kubernetes.io/name: ingress-nginx
    toPorts:
    - ports:
      - port: "8001"
      - port: "8002"
      - port: "8003"
      - port: "8004"
      - port: "8005"
      - port: "8006"
      - port: "8007"
      - port: "8008"
```

#### 서비스 -> 서비스 (동기 호출)

```yaml
# infrastructure/k8s/network-policies/allow-order-to-product.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-order-to-product
  namespace: ecommerce
spec:
  endpointSelector:
    matchLabels:
      app: product-service
  ingress:
  - fromEndpoints:
    - matchLabels:
        app: order-service
    toPorts:
    - ports:
      - port: "8002"
        protocol: TCP
      rules:
        http:
        - method: GET
          path: "/api/v1/products/.*"
        - method: POST
          path: "/api/v1/products/.*/stock/.*"
---
# infrastructure/k8s/network-policies/allow-order-to-user.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-order-to-user
  namespace: ecommerce
spec:
  endpointSelector:
    matchLabels:
      app: user-service
  ingress:
  - fromEndpoints:
    - matchLabels:
        app: order-service
    toPorts:
    - ports:
      - port: "8001"
        protocol: TCP
      rules:
        http:
        - method: GET
          path: "/api/v1/users/.*"
---
# infrastructure/k8s/network-policies/allow-review-to-order.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-review-to-order
  namespace: ecommerce
spec:
  endpointSelector:
    matchLabels:
      app: order-service
  ingress:
  - fromEndpoints:
    - matchLabels:
        app: review-service
    toPorts:
    - ports:
      - port: "8003"
        protocol: TCP
      rules:
        http:
        - method: GET
          path: "/api/v1/orders/.*"
```

#### 서비스 -> 데이터 계층

```yaml
# infrastructure/k8s/network-policies/allow-services-to-postgresql.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-services-to-postgresql
  namespace: ecommerce-data
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/name: postgresql
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: ecommerce
        app.kubernetes.io/part-of: ecommerce
    toPorts:
    - ports:
      - port: "5432"
        protocol: TCP
---
# infrastructure/k8s/network-policies/allow-services-to-redis.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-services-to-redis
  namespace: ecommerce-data
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/name: redis
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: ecommerce
        app.kubernetes.io/part-of: ecommerce
    toPorts:
    - ports:
      - port: "6379"
        protocol: TCP
---
# infrastructure/k8s/network-policies/allow-services-to-rabbitmq.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-services-to-rabbitmq
  namespace: ecommerce-data
spec:
  endpointSelector:
    matchLabels:
      app.kubernetes.io/name: rabbitmq
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: ecommerce
        app.kubernetes.io/part-of: ecommerce
    toPorts:
    - ports:
      - port: "5672"
        protocol: TCP
---
# infrastructure/k8s/network-policies/allow-search-to-elasticsearch.yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: allow-search-to-elasticsearch
  namespace: ecommerce-data
spec:
  endpointSelector:
    matchLabels:
      app: elasticsearch-master
  ingress:
  - fromEndpoints:
    - matchLabels:
        io.kubernetes.pod.namespace: ecommerce
        app: search-service
    toPorts:
    - ports:
      - port: "9200"
        protocol: TCP
```

### 1.3 네트워크 정책 일괄 적용

```bash
# 모든 네트워크 정책 적용
kubectl --kubeconfig kubeconfig/dev.yaml apply -f \
  infrastructure/k8s/network-policies/

# 정책 확인
kubectl --kubeconfig kubeconfig/dev.yaml get ciliumnetworkpolicies -A

# 정책 테스트 (허용된 통신)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/order-service -- curl -s http://product-service:8002/health

# 정책 테스트 (차단된 통신 - 타임아웃 예상)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/search-service -- curl -s --max-time 3 http://payment-service:8004/health
```

### 1.4 Hubble로 네트워크 플로우 확인

```bash
# Hubble CLI로 트래픽 관측
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  port-forward svc/hubble-relay 4245:80 &

# 차단된 트래픽 확인
hubble observe --namespace ecommerce --verdict DROPPED

# 특정 서비스의 트래픽 확인
hubble observe --namespace ecommerce --to-label app=postgresql

# L7 HTTP 트래픽 확인
hubble observe --namespace ecommerce --protocol http
```

---

## 2. RBAC - ServiceAccount별 권한

### 2.1 서비스별 ServiceAccount

```yaml
# infrastructure/k8s/rbac/service-accounts.yaml

# 이커머스 서비스 공통 ServiceAccount
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: user-service
  namespace: ecommerce
  labels:
    app: user-service
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: product-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: order-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: payment-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: delivery-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: search-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: review-service
  namespace: ecommerce
---
apiVersion: v1
kind: ServiceAccount
metadata:
  name: notification-service
  namespace: ecommerce
```

### 2.2 Role 및 RoleBinding

```yaml
# infrastructure/k8s/rbac/roles.yaml

# 서비스가 자신의 ConfigMap/Secret만 읽을 수 있는 Role
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: ecommerce-service-role
  namespace: ecommerce
rules:
- apiGroups: [""]
  resources: ["configmaps", "secrets"]
  verbs: ["get", "list", "watch"]
- apiGroups: [""]
  resources: ["pods"]
  verbs: ["get", "list"]
---
# 모든 서비스 ServiceAccount에 바인딩
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: ecommerce-service-binding
  namespace: ecommerce
subjects:
- kind: ServiceAccount
  name: user-service
- kind: ServiceAccount
  name: product-service
- kind: ServiceAccount
  name: order-service
- kind: ServiceAccount
  name: payment-service
- kind: ServiceAccount
  name: delivery-service
- kind: ServiceAccount
  name: search-service
- kind: ServiceAccount
  name: review-service
- kind: ServiceAccount
  name: notification-service
roleRef:
  kind: Role
  name: ecommerce-service-role
  apiGroup: rbac.authorization.k8s.io
---
# CI/CD용 ServiceAccount (ArgoCD)
apiVersion: v1
kind: ServiceAccount
metadata:
  name: argocd-deployer
  namespace: ecommerce
---
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: argocd-deployer-role
  namespace: ecommerce
rules:
- apiGroups: ["", "apps", "autoscaling", "networking.k8s.io", "batch"]
  resources: ["*"]
  verbs: ["*"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: argocd-deployer-binding
  namespace: ecommerce
subjects:
- kind: ServiceAccount
  name: argocd-deployer
roleRef:
  kind: Role
  name: argocd-deployer-role
  apiGroup: rbac.authorization.k8s.io
```

### 2.3 RBAC 적용

```bash
kubectl --kubeconfig kubeconfig/dev.yaml apply -f infrastructure/k8s/rbac/

# 권한 확인
kubectl --kubeconfig kubeconfig/dev.yaml auth can-i get secrets \
  --as=system:serviceaccount:ecommerce:user-service -n ecommerce

kubectl --kubeconfig kubeconfig/dev.yaml auth can-i delete deployments \
  --as=system:serviceaccount:ecommerce:user-service -n ecommerce
# 결과: no (서비스 SA는 deployment 삭제 불가)
```

---

## 3. Pod Security Standards

### 3.1 Restricted PSS 적용

```yaml
# infrastructure/k8s/pod-security/namespace-labels.yaml
apiVersion: v1
kind: Namespace
metadata:
  name: ecommerce
  labels:
    pod-security.kubernetes.io/enforce: restricted
    pod-security.kubernetes.io/audit: restricted
    pod-security.kubernetes.io/warn: restricted
---
apiVersion: v1
kind: Namespace
metadata:
  name: ecommerce-data
  labels:
    pod-security.kubernetes.io/enforce: baseline
    pod-security.kubernetes.io/audit: restricted
    pod-security.kubernetes.io/warn: restricted
```

### 3.2 Pod SecurityContext 설정

```yaml
# Deployment의 Pod spec에 적용
spec:
  template:
    spec:
      securityContext:
        runAsNonRoot: true
        runAsUser: 1000
        runAsGroup: 1000
        fsGroup: 1000
        seccompProfile:
          type: RuntimeDefault
      containers:
      - name: user-service
        securityContext:
          allowPrivilegeEscalation: false
          readOnlyRootFilesystem: true
          capabilities:
            drop:
            - ALL
        volumeMounts:
        - name: tmp
          mountPath: /tmp
      volumes:
      - name: tmp
        emptyDir: {}
```

```bash
# PSS 적용
kubectl --kubeconfig kubeconfig/dev.yaml apply -f \
  infrastructure/k8s/pod-security/namespace-labels.yaml

# PSS 위반 확인 (dry-run)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  label --dry-run=server --overwrite ns ecommerce \
  pod-security.kubernetes.io/enforce=restricted
```

---

## 4. Sealed Secrets 설정

### 4.1 Sealed Secrets 컨트롤러 설치

```bash
# Sealed Secrets 설치
helm repo add sealed-secrets https://bitnami-labs.github.io/sealed-secrets
helm repo update

helm install sealed-secrets sealed-secrets/sealed-secrets \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace kube-system \
  --set resources.requests.cpu=50m \
  --set resources.requests.memory=64Mi

# kubeseal CLI 설치
brew install kubeseal
```

### 4.2 Secret 암호화

```bash
# 일반 Secret 생성 (파일)
cat > /tmp/user-service-secret.yaml << 'EOF'
apiVersion: v1
kind: Secret
metadata:
  name: user-service-secret
  namespace: ecommerce
type: Opaque
stringData:
  DATABASE_URL: "postgresql+asyncpg://ecommerce_admin:changeme-postgres@postgresql.ecommerce-data.svc.cluster.local:5432/user_db"
  REDIS_URL: "redis://:changeme-redis@redis-master.ecommerce-data.svc.cluster.local:6379/0"
  RABBITMQ_URL: "amqp://ecommerce_admin:changeme-rabbitmq@rabbitmq.ecommerce-data.svc.cluster.local:5672/"
  JWT_SECRET_KEY: "changeme-jwt-secret"
EOF

# kubeseal로 암호화
kubeseal --kubeconfig kubeconfig/dev.yaml \
  --format yaml \
  < /tmp/user-service-secret.yaml \
  > infrastructure/k8s/sealed-secrets/user-service-sealed.yaml

# 원본 Secret 파일 삭제 (보안)
rm /tmp/user-service-secret.yaml

# SealedSecret 적용 (자동으로 Secret으로 복호화됨)
kubectl --kubeconfig kubeconfig/dev.yaml apply -f \
  infrastructure/k8s/sealed-secrets/user-service-sealed.yaml

# 복호화된 Secret 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get secret user-service-secret
```

### 4.3 모든 서비스 Secret 암호화

```bash
for svc in user product order payment delivery search review notification; do
  echo "Sealing ${svc}-service secret..."
  kubeseal --kubeconfig kubeconfig/dev.yaml \
    --format yaml \
    < /tmp/${svc}-service-secret.yaml \
    > infrastructure/k8s/sealed-secrets/${svc}-service-sealed.yaml
done

# Git에 암호화된 Secret만 커밋 (안전)
git add infrastructure/k8s/sealed-secrets/
git commit -m "chore: add sealed secrets for all services"
```

---

## 5. mTLS 설정 (Istio)

### 5.1 PeerAuthentication (Strict mTLS)

```yaml
# infrastructure/k8s/istio/peer-authentication.yaml
apiVersion: security.istio.io/v1beta1
kind: PeerAuthentication
metadata:
  name: ecommerce-mtls
  namespace: ecommerce
spec:
  mtls:
    mode: STRICT
---
# 데이터 계층도 mTLS 적용
apiVersion: security.istio.io/v1beta1
kind: PeerAuthentication
metadata:
  name: ecommerce-data-mtls
  namespace: ecommerce-data
spec:
  mtls:
    mode: STRICT
```

### 5.2 AuthorizationPolicy

```yaml
# infrastructure/k8s/istio/authorization-policy.yaml
# 기본 차단
apiVersion: security.istio.io/v1beta1
kind: AuthorizationPolicy
metadata:
  name: deny-all
  namespace: ecommerce
spec:
  {}  # 빈 spec = 모든 트래픽 차단
---
# Ingress -> 모든 서비스 허용
apiVersion: security.istio.io/v1beta1
kind: AuthorizationPolicy
metadata:
  name: allow-ingress
  namespace: ecommerce
spec:
  action: ALLOW
  rules:
  - from:
    - source:
        namespaces: ["ingress-nginx"]
---
# order-service -> product-service, user-service 허용
apiVersion: security.istio.io/v1beta1
kind: AuthorizationPolicy
metadata:
  name: allow-order-to-product
  namespace: ecommerce
spec:
  selector:
    matchLabels:
      app: product-service
  action: ALLOW
  rules:
  - from:
    - source:
        principals: ["cluster.local/ns/ecommerce/sa/order-service"]
    to:
    - operation:
        methods: ["GET", "POST"]
        paths: ["/api/v1/products/*"]
```

### 5.3 mTLS 적용 및 확인

```bash
# Istio 사이드카 인젝션 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pods -o jsonpath='{range .items[*]}{.metadata.name}{"\t"}{.spec.containers[*].name}{"\n"}{end}'

# mTLS 정책 적용
kubectl --kubeconfig kubeconfig/dev.yaml apply -f \
  infrastructure/k8s/istio/

# mTLS 연결 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/order-service -c istio-proxy -- \
  openssl s_client -connect product-service:8002 -showcerts 2>/dev/null | head -20

# istioctl로 mTLS 상태 확인
istioctl --kubeconfig kubeconfig/dev.yaml x describe pod \
  $(kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pod -l app=user-service -o name | head -1) \
  -n ecommerce
```

---

## 6. 이미지 스캔 (Trivy)

### 6.1 Harbor 자동 스캔

Harbor에 이미지를 푸시하면 자동으로 Trivy 스캔이 실행된다 (Harbor 설치 시 `trivy.enabled=true` 설정).

```bash
# Harbor UI에서 스캔 결과 확인
open http://$(tart ip platform-worker2):30443

# Harbor API로 스캔 결과 조회
HARBOR_URL="http://$(tart ip platform-worker2):30443"
curl -s -u "admin:Harbor12345" \
  "${HARBOR_URL}/api/v2.0/projects/ecommerce/repositories/user-service/artifacts/latest?with_scan_overview=true" | jq '.scan_overview'
```

### 6.2 CI 파이프라인에서 Trivy 스캔

```bash
# Trivy CLI 설치
brew install trivy

# 이미지 스캔
trivy image harbor.ecommerce.local:30443/ecommerce/user-service:1.0.0

# 심각도 필터 (CRITICAL, HIGH만)
trivy image --severity CRITICAL,HIGH \
  harbor.ecommerce.local:30443/ecommerce/user-service:1.0.0

# JSON 출력 (CI 파이프라인용)
trivy image --format json --output trivy-report.json \
  harbor.ecommerce.local:30443/ecommerce/user-service:1.0.0

# CRITICAL 취약점이 있으면 실패 (CI에서 사용)
trivy image --exit-code 1 --severity CRITICAL \
  harbor.ecommerce.local:30443/ecommerce/user-service:1.0.0

# Dockerfile 스캔
trivy config services/user-service/Dockerfile

# 파일시스템 스캔 (종속성 취약점)
trivy fs services/user-service/requirements.txt
```

### 6.3 Admission Controller로 취약한 이미지 차단

```yaml
# 취약한 이미지의 배포를 차단하는 정책 (OPA Gatekeeper 또는 Kyverno 활용 가능)
# 예: Kyverno 정책
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: require-image-scan
spec:
  validationFailureAction: Enforce
  rules:
  - name: check-image-tag
    match:
      resources:
        kinds:
        - Pod
        namespaces:
        - ecommerce
    validate:
      message: "latest 태그 사용 금지. 특정 버전 태그를 사용하세요."
      pattern:
        spec:
          containers:
          - image: "!*:latest"
```

---

## 7. 보안 체크리스트

```
[ ] Default Deny NetworkPolicy 적용
[ ] 서비스별 CiliumNetworkPolicy L7 규칙 적용
[ ] 서비스별 ServiceAccount 분리
[ ] RBAC 최소 권한 원칙 적용
[ ] Pod Security Standards (restricted) 적용
[ ] Sealed Secrets로 시크릿 암호화
[ ] Git에 평문 Secret 커밋되지 않았는지 확인
[ ] Istio mTLS STRICT 모드 적용
[ ] AuthorizationPolicy 적용
[ ] Harbor Trivy 자동 스캔 활성화
[ ] CI 파이프라인에 이미지 스캔 추가
[ ] latest 태그 사용 금지
[ ] 비루트 사용자로 컨테이너 실행
[ ] readOnlyRootFilesystem 설정
[ ] 리소스 제한 (requests/limits) 설정
```
