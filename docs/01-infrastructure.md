# 01. 인프라 구축 가이드

## 1. 사전 요구사항

### 1.1 하드웨어 요구사항

| 항목 | 최소 | 권장 |
|------|------|------|
| Mac | Apple Silicon (M1 이상) | M4 Max |
| RAM | 64 GB | 128 GB |
| 디스크 여유 공간 | 100 GB | 200 GB+ |
| macOS | 13 Ventura 이상 | 최신 버전 |

### 1.2 소프트웨어 의존성 설치

```bash
# Homebrew가 없다면 먼저 설치
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 필수 도구 설치
brew install tart kubectl helm jq sshpass terraform

# 버전 확인
tart --version
kubectl version --client
helm version
jq --version
sshpass -V
terraform version
```

| 도구 | 용도 |
|------|------|
| `tart` | Apple Hypervisor.framework 기반 ARM64 VM 관리 |
| `kubectl` | Kubernetes CLI |
| `helm` | Kubernetes 패키지 매니저 |
| `jq` | JSON 파서 (설정 파일 파싱) |
| `sshpass` | SSH 비밀번호 자동 입력 |
| `terraform` | IaC 인프라 관리 |

---

## 2. Tart VM 생성 및 설정

### 2.1 기존 tart-infra 참조

이 프로젝트의 VM 구성은 `/Users/ywlee/sideproejct/tart-infra/`의 자동화 스크립트와 `clusters.json` 설정을 기반으로 한다. 이커머스 플랫폼용으로 동일한 4개 클러스터 구조를 사용한다.

### 2.2 clusters.json 설정

```json
{
  "base_image": "ghcr.io/cirruslabs/ubuntu:latest",
  "ssh_user": "admin",
  "ssh_password": "admin",
  "clusters": [
    {
      "name": "platform",
      "pod_cidr": "10.10.0.0/16",
      "service_cidr": "10.96.0.0/16",
      "nodes": [
        { "name": "platform-master", "role": "master", "cpu": 2, "memory": 4096, "disk": 20 },
        { "name": "platform-worker1", "role": "worker", "cpu": 3, "memory": 12288, "disk": 20 },
        { "name": "platform-worker2", "role": "worker", "cpu": 2, "memory": 8192, "disk": 20 }
      ]
    },
    {
      "name": "dev",
      "pod_cidr": "10.20.0.0/16",
      "service_cidr": "10.97.0.0/16",
      "nodes": [
        { "name": "dev-master", "role": "master", "cpu": 2, "memory": 4096, "disk": 20 },
        { "name": "dev-worker1", "role": "worker", "cpu": 2, "memory": 8192, "disk": 20 }
      ]
    },
    {
      "name": "staging",
      "pod_cidr": "10.30.0.0/16",
      "service_cidr": "10.98.0.0/16",
      "nodes": [
        { "name": "staging-master", "role": "master", "cpu": 2, "memory": 4096, "disk": 20 },
        { "name": "staging-worker1", "role": "worker", "cpu": 2, "memory": 8192, "disk": 20 }
      ]
    },
    {
      "name": "prod",
      "pod_cidr": "10.40.0.0/16",
      "service_cidr": "10.99.0.0/16",
      "nodes": [
        { "name": "prod-master", "role": "master", "cpu": 2, "memory": 3072, "disk": 20 },
        { "name": "prod-worker1", "role": "worker", "cpu": 2, "memory": 8192, "disk": 20 },
        { "name": "prod-worker2", "role": "worker", "cpu": 2, "memory": 8192, "disk": 20 }
      ]
    }
  ]
}
```

### 2.3 골든 이미지 빌드 (권장, 최초 1회)

containerd, kubeadm, kubelet, kubectl을 미리 설치한 VM 템플릿을 만든다. 이후 VM 생성 시 Phase 2~4를 건너뛸 수 있어 설치 시간이 크게 단축된다.

```bash
cd /Users/ywlee/sideproejct/tart-infra
./scripts/build-golden-image.sh    # 약 10분 소요
```

**골든 이미지 빌드 과정 (수동 실행 시):**

```bash
# 1. 베이스 이미지 클론
tart clone ghcr.io/cirruslabs/ubuntu:latest k8s-golden

# 2. VM 리소스 설정
tart set k8s-golden --cpu 2 --memory 4096 --disk-size 20

# 3. VM 시작
tart run k8s-golden &

# 4. IP 대기 (최대 60회, 3초 간격)
for i in $(seq 1 60); do
  VM_IP=$(tart ip k8s-golden 2>/dev/null)
  if [ -n "$VM_IP" ]; then
    echo "VM IP: $VM_IP"
    break
  fi
  sleep 3
done

# 5. SSH로 노드 준비
sshpass -p admin ssh -o StrictHostKeyChecking=no admin@$VM_IP << 'EOF'
# swap 비활성화
sudo swapoff -a
sudo sed -i '/swap/d' /etc/fstab

# 커널 모듈 로드
cat <<MODULES | sudo tee /etc/modules-load.d/k8s.conf
overlay
br_netfilter
MODULES
sudo modprobe overlay
sudo modprobe br_netfilter

# sysctl 설정
cat <<SYSCTL | sudo tee /etc/sysctl.d/k8s.conf
net.bridge.bridge-nf-call-iptables  = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward                 = 1
SYSCTL
sudo sysctl --system
EOF

# 6. containerd 설치
sshpass -p admin ssh admin@$VM_IP << 'EOF'
# containerd 설치
sudo apt-get update
sudo apt-get install -y containerd

# SystemdCgroup 설정
sudo mkdir -p /etc/containerd
containerd config default | sudo tee /etc/containerd/config.toml
sudo sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
sudo systemctl restart containerd
sudo systemctl enable containerd
EOF

# 7. kubeadm, kubelet, kubectl 설치
sshpass -p admin ssh admin@$VM_IP << 'EOF'
# Kubernetes APT 저장소 추가
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates curl gpg

# 서명 키 추가
curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.31/deb/Release.key | \
  sudo gpg --dearmor -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg

# 저장소 추가
echo 'deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v1.31/deb/ /' | \
  sudo tee /etc/apt/sources.list.d/kubernetes.list

# 설치 및 버전 고정
sudo apt-get update
sudo apt-get install -y kubelet kubeadm kubectl
sudo apt-mark hold kubelet kubeadm kubectl

# kubelet 활성화
sudo systemctl enable kubelet
EOF

# 8. 이미지 사전 pull (선택사항, 설치 속도 향상)
sshpass -p admin ssh admin@$VM_IP << 'EOF'
sudo kubeadm config images pull --kubernetes-version v1.31.0
EOF

# 9. VM 정지 및 스냅샷 생성
tart stop k8s-golden
```

빌드 완료 후 `clusters.json`의 `base_image`를 변경:

```diff
- "base_image": "ghcr.io/cirruslabs/ubuntu:latest",
+ "base_image": "k8s-golden",
```

### 2.4 VM 생성 (Phase 1)

```bash
# clusters.json에서 노드 목록을 읽어 일괄 생성
BASE_IMAGE=$(jq -r '.base_image' config/clusters.json)

# 각 노드에 대해 실행
for node in $(jq -c '.clusters[].nodes[]' config/clusters.json); do
  NAME=$(echo $node | jq -r '.name')
  CPU=$(echo $node | jq -r '.cpu')
  MEMORY=$(echo $node | jq -r '.memory')
  DISK=$(echo $node | jq -r '.disk')

  echo "Creating VM: $NAME (CPU: $CPU, Memory: ${MEMORY}MB, Disk: ${DISK}GB)"

  # VM 클론
  tart clone $BASE_IMAGE $NAME

  # 리소스 할당
  tart set $NAME --cpu $CPU --memory $MEMORY --disk-size $DISK

  # VM 시작 (백그라운드)
  tart run $NAME &
done

# 모든 VM의 IP가 할당될 때까지 대기
for node in $(jq -c '.clusters[].nodes[]' config/clusters.json); do
  NAME=$(echo $node | jq -r '.name')
  echo -n "Waiting for $NAME IP..."
  for i in $(seq 1 60); do
    VM_IP=$(tart ip $NAME 2>/dev/null)
    if [ -n "$VM_IP" ]; then
      echo " $VM_IP"
      break
    fi
    sleep 3
  done
done
```

### 2.5 노드 준비 (Phase 2) - 골든 이미지 미사용 시

```bash
SSH_USER="admin"
SSH_PASS="admin"

for node in $(jq -c '.clusters[].nodes[]' config/clusters.json); do
  NAME=$(echo $node | jq -r '.name')
  VM_IP=$(tart ip $NAME)

  echo "Preparing node: $NAME ($VM_IP)"

  sshpass -p $SSH_PASS ssh -o StrictHostKeyChecking=no $SSH_USER@$VM_IP << 'REMOTE'
    # swap 비활성화
    sudo swapoff -a
    sudo sed -i '/swap/d' /etc/fstab

    # 필수 커널 모듈
    cat <<EOF | sudo tee /etc/modules-load.d/k8s.conf
overlay
br_netfilter
EOF
    sudo modprobe overlay
    sudo modprobe br_netfilter

    # 네트워크 설정
    cat <<EOF | sudo tee /etc/sysctl.d/k8s.conf
net.bridge.bridge-nf-call-iptables  = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward                 = 1
EOF
    sudo sysctl --system
REMOTE
done
```

---

## 3. kubeadm 클러스터 부트스트랩

### 3.1 컨테이너 런타임 설치 (Phase 3) - 골든 이미지 미사용 시

```bash
for node in $(jq -c '.clusters[].nodes[]' config/clusters.json); do
  NAME=$(echo $node | jq -r '.name')
  VM_IP=$(tart ip $NAME)

  sshpass -p admin ssh admin@$VM_IP << 'REMOTE'
    # containerd 설치
    sudo apt-get update
    sudo apt-get install -y containerd

    # SystemdCgroup 활성화
    sudo mkdir -p /etc/containerd
    containerd config default | sudo tee /etc/containerd/config.toml
    sudo sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml

    sudo systemctl restart containerd
    sudo systemctl enable containerd
REMOTE
done
```

### 3.2 kubeadm / kubelet / kubectl 설치 (Phase 4) - 골든 이미지 미사용 시

```bash
for node in $(jq -c '.clusters[].nodes[]' config/clusters.json); do
  NAME=$(echo $node | jq -r '.name')
  VM_IP=$(tart ip $NAME)

  sshpass -p admin ssh admin@$VM_IP << 'REMOTE'
    sudo apt-get update
    sudo apt-get install -y apt-transport-https ca-certificates curl gpg

    curl -fsSL https://pkgs.k8s.io/core:/stable:/v1.31/deb/Release.key | \
      sudo gpg --dearmor -o /etc/apt/keyrings/kubernetes-apt-keyring.gpg

    echo 'deb [signed-by=/etc/apt/keyrings/kubernetes-apt-keyring.gpg] https://pkgs.k8s.io/core:/stable:/v1.31/deb/ /' | \
      sudo tee /etc/apt/sources.list.d/kubernetes.list

    sudo apt-get update
    sudo apt-get install -y kubelet kubeadm kubectl
    sudo apt-mark hold kubelet kubeadm kubectl
    sudo systemctl enable kubelet
REMOTE
done
```

### 3.3 클러스터 초기화 (Phase 5)

각 클러스터의 마스터 노드에서 `kubeadm init`을 실행하고, 워커 노드를 조인시킨다.

```bash
# 클러스터별 초기화
for cluster in $(jq -c '.clusters[]' config/clusters.json); do
  CLUSTER_NAME=$(echo $cluster | jq -r '.name')
  POD_CIDR=$(echo $cluster | jq -r '.pod_cidr')
  SERVICE_CIDR=$(echo $cluster | jq -r '.service_cidr')

  # 마스터 노드 찾기
  MASTER_NAME=$(echo $cluster | jq -r '.nodes[] | select(.role=="master") | .name')
  MASTER_IP=$(tart ip $MASTER_NAME)

  echo "=== Initializing cluster: $CLUSTER_NAME ==="
  echo "Master: $MASTER_NAME ($MASTER_IP)"

  # kubeadm init 실행
  JOIN_CMD=$(sshpass -p admin ssh admin@$MASTER_IP << REMOTE
    sudo kubeadm init \
      --pod-network-cidr=$POD_CIDR \
      --service-cidr=$SERVICE_CIDR \
      --skip-phases=addon/kube-proxy \
      --kubernetes-version=v1.31.0 \
      --apiserver-advertise-address=$MASTER_IP \
      2>&1 | tail -2
REMOTE
  )

  # kubectl 설정
  sshpass -p admin ssh admin@$MASTER_IP << 'REMOTE'
    mkdir -p $HOME/.kube
    sudo cp /etc/kubernetes/admin.conf $HOME/.kube/config
    sudo chown $(id -u):$(id -g) $HOME/.kube/config
REMOTE

  # kubeconfig 다운로드
  mkdir -p kubeconfig
  sshpass -p admin scp admin@$MASTER_IP:~/.kube/config kubeconfig/${CLUSTER_NAME}.yaml

  # kubeconfig의 서버 주소를 외부 IP로 변경
  sed -i '' "s|https://.*:6443|https://$MASTER_IP:6443|g" kubeconfig/${CLUSTER_NAME}.yaml

  # 워커 노드 조인
  for worker in $(echo $cluster | jq -c '.nodes[] | select(.role=="worker")'); do
    WORKER_NAME=$(echo $worker | jq -r '.name')
    WORKER_IP=$(tart ip $WORKER_NAME)

    echo "Joining worker: $WORKER_NAME ($WORKER_IP)"

    # join 토큰 생성
    JOIN_TOKEN=$(sshpass -p admin ssh admin@$MASTER_IP \
      "sudo kubeadm token create --print-join-command 2>/dev/null")

    # 워커 조인
    sshpass -p admin ssh admin@$WORKER_IP "sudo $JOIN_TOKEN"
  done

  echo "=== Cluster $CLUSTER_NAME initialized ==="
done
```

### 3.4 클러스터 상태 확인

```bash
# 각 클러스터 노드 상태 확인
for cluster in platform dev staging prod; do
  echo "=== $cluster cluster ==="
  kubectl --kubeconfig kubeconfig/${cluster}.yaml get nodes -o wide
  echo ""
done
```

---

## 4. Cilium CNI 설치 (Phase 6)

### 4.1 Cilium 설치

kube-proxy를 완전 대체하는 eBPF 기반 CNI를 설치한다.

```bash
# Cilium Helm 저장소 추가
helm repo add cilium https://helm.cilium.io/
helm repo update

# 클러스터별 Cilium 설치
for cluster in platform dev staging prod; do
  MASTER_IP=$(tart ip ${cluster}-master)
  KUBECONFIG_PATH="kubeconfig/${cluster}.yaml"

  echo "=== Installing Cilium on $cluster ==="

  helm install cilium cilium/cilium \
    --kubeconfig $KUBECONFIG_PATH \
    --namespace kube-system \
    --version 1.16.5 \
    --set kubeProxyReplacement=true \
    --set k8sServiceHost=$MASTER_IP \
    --set k8sServicePort=6443 \
    --set hubble.enabled=true \
    --set hubble.relay.enabled=true \
    --set hubble.ui.enabled=true \
    --set ipam.operator.clusterPoolIPv4PodCIDRList="{$(jq -r ".clusters[] | select(.name==\"$cluster\") | .pod_cidr" config/clusters.json)}" \
    --set bpf.masquerade=true \
    --set operator.replicas=1

  # Cilium 상태 확인 대기
  echo "Waiting for Cilium to be ready..."
  kubectl --kubeconfig $KUBECONFIG_PATH -n kube-system \
    rollout status daemonset/cilium --timeout=300s

  echo "=== Cilium installed on $cluster ==="
done
```

### 4.2 Cilium 설치 확인

```bash
# Cilium 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml \
  exec -n kube-system ds/cilium -- cilium status

# Hubble 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml \
  -n kube-system get pods -l app.kubernetes.io/name=hubble-relay

# 노드 상태 확인 (모든 노드 Ready 상태여야 함)
kubectl --kubeconfig kubeconfig/dev.yaml get nodes
```

---

## 5. MetalLB + NGINX Ingress 설정

### 5.1 MetalLB 설치

베어메탈 환경에서 LoadBalancer 타입 서비스를 지원하기 위해 MetalLB를 설치한다.

```bash
# MetalLB 설치 (dev, staging, prod 클러스터)
for cluster in dev staging prod; do
  KUBECONFIG_PATH="kubeconfig/${cluster}.yaml"
  WORKER_IP=$(tart ip ${cluster}-worker1)

  # MetalLB 네임스페이스 생성 및 설치
  kubectl --kubeconfig $KUBECONFIG_PATH apply -f \
    https://raw.githubusercontent.com/metallb/metallb/v0.14.8/config/manifests/metallb-native.yaml

  # MetalLB가 준비될 때까지 대기
  kubectl --kubeconfig $KUBECONFIG_PATH -n metallb-system \
    rollout status deployment/controller --timeout=120s

  # IP 주소 풀 설정 (워커 노드 IP 대역 사용)
  # 워커 IP의 서브넷에서 10개 IP를 할당
  IP_PREFIX=$(echo $WORKER_IP | cut -d. -f1-3)

  cat <<EOF | kubectl --kubeconfig $KUBECONFIG_PATH apply -f -
apiVersion: metallb.io/v1beta1
kind: IPAddressPool
metadata:
  name: default-pool
  namespace: metallb-system
spec:
  addresses:
  - ${IP_PREFIX}.200-${IP_PREFIX}.210
---
apiVersion: metallb.io/v1beta1
kind: L2Advertisement
metadata:
  name: default
  namespace: metallb-system
spec:
  ipAddressPools:
  - default-pool
EOF

  echo "MetalLB installed on $cluster (IP pool: ${IP_PREFIX}.200-210)"
done
```

### 5.2 NGINX Ingress Controller 설치

```bash
# Ingress-NGINX Helm 저장소 추가
helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx
helm repo update

# 클러스터별 NGINX Ingress 설치
for cluster in dev staging prod; do
  KUBECONFIG_PATH="kubeconfig/${cluster}.yaml"

  helm install ingress-nginx ingress-nginx/ingress-nginx \
    --kubeconfig $KUBECONFIG_PATH \
    --namespace ingress-nginx \
    --create-namespace \
    --set controller.service.type=LoadBalancer \
    --set controller.replicaCount=1 \
    --set controller.resources.requests.cpu=100m \
    --set controller.resources.requests.memory=128Mi \
    --set controller.resources.limits.cpu=500m \
    --set controller.resources.limits.memory=512Mi \
    --set controller.config.use-forwarded-headers="true" \
    --set controller.config.proxy-body-size="50m" \
    --set controller.metrics.enabled=true

  # 설치 확인
  kubectl --kubeconfig $KUBECONFIG_PATH -n ingress-nginx \
    rollout status deployment/ingress-nginx-controller --timeout=120s

  # External IP 확인
  kubectl --kubeconfig $KUBECONFIG_PATH -n ingress-nginx \
    get svc ingress-nginx-controller

  echo "NGINX Ingress installed on $cluster"
done
```

### 5.3 이커머스 Ingress 규칙 설정

```bash
# dev 클러스터 예시
cat <<'EOF' | kubectl --kubeconfig kubeconfig/dev.yaml apply -f -
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: ecommerce-ingress
  namespace: ecommerce
  annotations:
    nginx.ingress.kubernetes.io/rate-limit: "100"
    nginx.ingress.kubernetes.io/rate-limit-window: "1m"
    nginx.ingress.kubernetes.io/proxy-body-size: "50m"
    nginx.ingress.kubernetes.io/ssl-redirect: "false"
spec:
  ingressClassName: nginx
  rules:
  - host: api.ecommerce.local
    http:
      paths:
      - path: /api/v1/users
        pathType: Prefix
        backend:
          service:
            name: user-service
            port:
              number: 8001
      - path: /api/v1/products
        pathType: Prefix
        backend:
          service:
            name: product-service
            port:
              number: 8002
      - path: /api/v1/orders
        pathType: Prefix
        backend:
          service:
            name: order-service
            port:
              number: 8003
      - path: /api/v1/payments
        pathType: Prefix
        backend:
          service:
            name: payment-service
            port:
              number: 8004
      - path: /api/v1/deliveries
        pathType: Prefix
        backend:
          service:
            name: delivery-service
            port:
              number: 8005
      - path: /api/v1/search
        pathType: Prefix
        backend:
          service:
            name: search-service
            port:
              number: 8006
      - path: /api/v1/reviews
        pathType: Prefix
        backend:
          service:
            name: review-service
            port:
              number: 8007
      - path: /api/v1/notifications
        pathType: Prefix
        backend:
          service:
            name: notification-service
            port:
              number: 8008
EOF
```

---

## 6. 환경별 네트워크 구성

### 6.1 네트워크 CIDR 요약

| 클러스터 | Pod CIDR | Service CIDR | 용도 |
|----------|----------|--------------|------|
| platform | `10.10.0.0/16` | `10.96.0.0/16` | 관제/모니터링/CI/CD |
| dev | `10.20.0.0/16` | `10.97.0.0/16` | 개발/실험 |
| staging | `10.30.0.0/16` | `10.98.0.0/16` | 사전 검증 |
| prod | `10.40.0.0/16` | `10.99.0.0/16` | 프로덕션 |

### 6.2 VM 네트워크

```
Mac Host (192.168.64.0/24 - Tart NAT Bridge)
  │
  ├── platform-master  : 192.168.64.x (DHCP)
  ├── platform-worker1 : 192.168.64.x
  ├── platform-worker2 : 192.168.64.x
  ├── dev-master       : 192.168.64.x
  ├── dev-worker1      : 192.168.64.x
  ├── staging-master   : 192.168.64.x
  ├── staging-worker1  : 192.168.64.x
  ├── prod-master      : 192.168.64.x
  ├── prod-worker1     : 192.168.64.x
  └── prod-worker2     : 192.168.64.x
```

> **참고**: Tart VM의 IP는 DHCP로 할당되므로 재부팅 시 변경될 수 있다. `tart ip <vm-name>` 명령으로 확인할 것.

### 6.3 NodePort 할당 계획

| 서비스 | NodePort | 클러스터 |
|--------|----------|---------|
| Grafana | 30300 | platform |
| AlertManager | 30903 | platform |
| ArgoCD | 30800 | platform |
| Jenkins | 30900 | platform |
| Hubble UI | 31235 | platform |
| Harbor | 30443 | platform |
| NGINX Ingress HTTP | 30080 | dev/staging/prod |
| NGINX Ingress HTTPS | 30443 | dev/staging/prod |

### 6.4 서비스별 내부 포트

```
ecommerce namespace:
  user-service:         ClusterIP  8001
  product-service:      ClusterIP  8002
  order-service:        ClusterIP  8003
  payment-service:      ClusterIP  8004
  delivery-service:     ClusterIP  8005
  search-service:       ClusterIP  8006
  review-service:       ClusterIP  8007
  notification-service: ClusterIP  8008

ecommerce-data namespace:
  postgresql:           ClusterIP  5432
  redis:                ClusterIP  6379
  rabbitmq:             ClusterIP  5672 (AMQP), 15672 (Management)
  elasticsearch:        ClusterIP  9200 (HTTP), 9300 (Transport)
```

---

## 7. 전체 설치 실행

### 7.1 자동화 스크립트 실행 (권장)

기존 tart-infra의 자동화 스크립트를 활용:

```bash
cd /Users/ywlee/sideproejct/tart-infra

# 방법 1: 인프라 + 대시보드 한 번에
./scripts/demo.sh

# 방법 2: 인프라만 설치
./scripts/install.sh

# 방법 3: 기존 VM이 있으면 부팅만
./scripts/boot.sh
```

### 7.2 자동화 12단계 파이프라인

```
Phase 1  → VM 10개 생성 (tart clone + 리소스 할당)
Phase 2  → 노드 준비 (swap off, kernel modules, sysctl)       ← 골든 이미지 시 스킵
Phase 3  → containerd 설치                                    ← 골든 이미지 시 스킵
Phase 4  → kubeadm, kubelet, kubectl 설치                     ← 골든 이미지 시 스킵
Phase 5  → K8s 4개 클러스터 초기화 (kubeadm init + worker join)
Phase 6  → Cilium CNI + Hubble 설치 (전체 클러스터)
Phase 7  → Prometheus + Grafana + Loki 모니터링 (platform)
Phase 8  → Jenkins + ArgoCD CI/CD (platform)
Phase 9  → AlertManager + 알림 규칙 (platform)
Phase 10 → CiliumNetworkPolicy L7 보안 (dev)
Phase 11 → metrics-server + HPA 오토스케일링 (dev, staging)
Phase 12 → Istio Service Mesh (dev)
```

### 7.3 이커머스 전용 네임스페이스 생성

자동화 스크립트 실행 후, 이커머스 서비스를 위한 네임스페이스를 추가 생성한다.

```bash
# 이커머스 네임스페이스 생성 (dev, staging, prod)
for cluster in dev staging prod; do
  KUBECONFIG_PATH="kubeconfig/${cluster}.yaml"

  kubectl --kubeconfig $KUBECONFIG_PATH create namespace ecommerce
  kubectl --kubeconfig $KUBECONFIG_PATH create namespace ecommerce-data

  # Istio 사이드카 인젝션 활성화
  kubectl --kubeconfig $KUBECONFIG_PATH label namespace ecommerce \
    istio-injection=enabled --overwrite

  echo "Namespaces created on $cluster"
done
```

### 7.4 설치 확인 명령어

```bash
# 전체 VM 상태 확인
for vm in platform-master platform-worker1 platform-worker2 \
          dev-master dev-worker1 staging-master staging-worker1 \
          prod-master prod-worker1 prod-worker2; do
  echo "$vm: $(tart ip $vm 2>/dev/null || echo 'not running')"
done

# 각 클러스터 노드 상태
for cluster in platform dev staging prod; do
  echo "=== $cluster ==="
  kubectl --kubeconfig kubeconfig/${cluster}.yaml get nodes -o wide
done

# Cilium 상태 확인
for cluster in platform dev staging prod; do
  echo "=== Cilium on $cluster ==="
  kubectl --kubeconfig kubeconfig/${cluster}.yaml -n kube-system \
    exec ds/cilium -- cilium status --brief
done

# Platform 서비스 상태
kubectl --kubeconfig kubeconfig/platform.yaml get pods -A

# dev 클러스터 ecommerce 네임스페이스 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get all
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data get all
```

---

## 8. 일상 운영

### 8.1 맥북 부팅 시

```bash
# VM 부팅
cd /Users/ywlee/sideproejct/tart-infra
./scripts/boot.sh

# 또는 VM 부팅 + 대시보드까지
./scripts/demo.sh --skip-install
```

### 8.2 맥북 종료 시

```bash
# 안전 종료 (드레인 → 정지)
./scripts/shutdown.sh
```

### 8.3 전체 삭제

```bash
# VM 전체 삭제
./scripts/destroy.sh

# 또는 Terraform 사용 시
cd terraform && terraform destroy
```

### 8.4 kubectl 멀티 클러스터 접속

```bash
# 개별 클러스터 접속
kubectl --kubeconfig kubeconfig/platform.yaml get nodes
kubectl --kubeconfig kubeconfig/dev.yaml get nodes

# 멀티 클러스터 통합
export KUBECONFIG=kubeconfig/platform.yaml:kubeconfig/dev.yaml:kubeconfig/staging.yaml:kubeconfig/prod.yaml
kubectl config get-contexts
kubectl config use-context kubernetes-admin@kubernetes  # 원하는 컨텍스트로 전환

# SSH 접속
ssh admin@$(tart ip dev-worker1)  # 비밀번호: admin
```
