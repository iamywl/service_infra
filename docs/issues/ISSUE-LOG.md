# 이슈 로그 (ISSUE-LOG)

이 문서는 이커머스 플랫폼 개발 과정에서 발생한(또는 발생 가능한) 주요 이슈와 해결 과정을 기록한다.
문서를 보고 재현 시 같은 문제를 겪지 않도록 예방책을 포함한다.

---

## 이슈 기록 템플릿

```markdown
### ISSUE-XXX: [이슈 제목]

**날짜**: YYYY-MM-DD
**심각도**: Critical / High / Medium / Low
**상태**: Open / In Progress / Resolved / Won't Fix
**영향 범위**: [영향 받는 서비스/클러스터]

#### 현상 (Symptom)
[무엇이 잘못되었는지 구체적으로 기술. 오류 메시지, 로그 포함]

#### 원인 (Root Cause)
[근본 원인 분석]

#### 해결 방법 (Resolution)
[해결을 위해 수행한 조치. 명령어 포함하여 재현 가능하게]

#### 예방 대책 (Prevention)
[재발 방지를 위한 조치]

#### 관련 파일
- [파일 경로]
```

---

## 주요 이슈 목록

---

### ISSUE-001: Apple Silicon ARM64 컨테이너 이미지 호환성

**날짜**: 프로젝트 초기
**심각도**: Critical
**상태**: Resolved
**영향 범위**: 전체 서비스 (dev, staging, prod 클러스터)

#### 현상 (Symptom)
- 일부 Docker 이미지가 `exec format error`로 실행 실패
- x86_64(AMD64) 전용 이미지가 ARM64 VM에서 동작하지 않음
- 특히 서드파티 이미지 (일부 Helm chart의 기본 이미지)에서 발생

```
standard_init_linux.go:228: exec user process caused: exec format error
```

Pod 상태가 `CrashLoopBackOff`로 표시되며, `kubectl describe pod`의 이벤트에서 위 오류 확인 가능.

#### 원인 (Root Cause)
- Tart VM은 Apple Hypervisor.framework 기반으로 ARM64(aarch64)만 지원
- 컨테이너 이미지가 `linux/amd64`만 제공하는 경우 ARM64 VM에서 실행 불가
- Docker Hub의 일부 이미지는 ARM64 manifest가 없음
- Helm chart가 기본값으로 ARM64 미지원 이미지를 참조하는 경우가 있음

#### 해결 방법 (Resolution)

```bash
# 1. 이미지 아키텍처 사전 확인
docker manifest inspect <image>:<tag> | jq '.manifests[].platform'

# 2. ARM64 지원 이미지 사용
# 공식 이미지 대부분은 multi-arch 지원:
#   - postgres:16-alpine (ARM64 지원 O)
#   - redis:7-alpine (ARM64 지원 O)
#   - rabbitmq:3-management-alpine (ARM64 지원 O)
#   - nginx:alpine (ARM64 지원 O)
#   - docker.elastic.co/elasticsearch/elasticsearch:8.15.3 (ARM64 지원 O)

# 3. ARM64 미지원 이미지는 직접 빌드
docker buildx build --platform linux/arm64 -t <image>:<tag> .

# 4. Helm chart에서 이미지 오버라이드
helm install <release> <chart> \
  --set image.repository=<arm64-compatible-image> \
  --set image.tag=<arm64-compatible-tag>
```

#### 예방 대책 (Prevention)
- 모든 이미지 선택 시 ARM64 호환성 먼저 확인
- Docker Hub 대신 공식 레지스트리(docker.elastic.co, quay.io 등) 이미지 우선 사용
- CI 파이프라인에서 `docker buildx --platform linux/arm64` 사용하여 빌드
- Dockerfile에서 `FROM --platform=linux/arm64` 명시
- Helm chart values에서 이미지를 명시적으로 지정 (기본값 의존 금지)

#### 영향 받는 이미지 참고표

| 이미지 | ARM64 지원 | 비고 |
|--------|-----------|------|
| postgres:16-alpine | O | 공식 multi-arch |
| redis:7-alpine | O | 공식 multi-arch |
| rabbitmq:3-management-alpine | O | 공식 multi-arch |
| docker.elastic.co/elasticsearch:8.15.3 | O | 8.x부터 공식 지원 |
| kong/httpbin | O | |
| quay.io/keycloak/keycloak | O | |
| jaegertracing/all-in-one | O | 1.50+ |

---

### ISSUE-002: kubeadm 초기화 시 cgroup v2 드라이버 불일치

**날짜**: 프로젝트 초기
**심각도**: Critical
**상태**: Resolved
**영향 범위**: 전체 클러스터 초기화

#### 현상 (Symptom)
- `kubeadm init` 실행 시 preflight check에서 경고/오류 발생
- kubelet이 시작 후 즉시 크래시
- `journalctl -u kubelet` 출력:

```
"Failed to run kubelet" err="failed to run Kubelet: misconfiguration:
kubelet cgroup driver: \"systemd\" is different from docker cgroup driver: \"cgroupfs\""
```

또는:
```
[ERROR CRI]: container runtime is not running
```

#### 원인 (Root Cause)
- Ubuntu 24.04(및 22.04+)는 기본적으로 cgroup v2 사용
- containerd의 기본 cgroup 드라이버가 `cgroupfs`이지만, kubelet은 `systemd`를 기대
- containerd 설정 파일(`/etc/containerd/config.toml`)에서 `SystemdCgroup = false`가 기본값
- cgroup 드라이버가 불일치하면 kubelet이 컨테이너 런타임과 통신할 수 없음

#### 해결 방법 (Resolution)

```bash
# containerd 설정 생성 및 SystemdCgroup 활성화
sudo mkdir -p /etc/containerd
containerd config default | sudo tee /etc/containerd/config.toml

# SystemdCgroup을 true로 변경
sudo sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml

# containerd 재시작
sudo systemctl restart containerd

# 설정 확인
grep SystemdCgroup /etc/containerd/config.toml
# 출력: SystemdCgroup = true

# kubeadm 설정에도 명시 (선택사항)
cat <<EOF > kubeadm-config.yaml
apiVersion: kubelet.config.k8s.io/v1beta1
kind: KubeletConfiguration
cgroupDriver: systemd
EOF
```

#### 예방 대책 (Prevention)
- 골든 이미지에 `SystemdCgroup = true` 설정 포함
- 자동화 스크립트 Phase 3 (`03-install-runtime.sh`)에서 자동 처리
- 노드 준비 체크리스트에 cgroup 드라이버 확인 항목 추가

#### 관련 파일
- `/Users/ywlee/sideproejct/tart-infra/scripts/install/03-install-runtime.sh`
- `/Users/ywlee/sideproejct/tart-infra/scripts/build-golden-image.sh`

---

### ISSUE-003: Tart VM 네트워크 브릿지 이슈

**날짜**: 프로젝트 초기
**심각도**: High
**상태**: Resolved
**영향 범위**: 전체 VM 네트워크

#### 현상 (Symptom)
- VM 부팅 후 IP가 할당되지 않음 (`tart ip <vm-name>` 결과 없음)
- VM 간 통신 불가
- Mac 호스트에서 VM에 SSH 접속 불가
- VM 재부팅 시 IP가 변경되어 kubeconfig의 서버 주소가 무효화
- `kubectl get nodes` 실행 시 `The connection to the server was refused`

#### 원인 (Root Cause)
- Tart는 macOS의 `vmnet` framework를 사용하여 NAT 네트워크 구성
- VM에 DHCP로 IP가 할당되므로 재부팅 시 IP 변경 가능
- VM이 완전히 부팅되기 전에 IP를 조회하면 결과 없음
- 동시에 많은 VM(10대)을 시작하면 DHCP 경합 발생 가능
- kubeconfig에 하드코딩된 서버 IP가 DHCP 변경 후 무효화

#### 해결 방법 (Resolution)

```bash
# 1. IP 할당 대기 (폴링 패턴)
vm_wait_for_ip() {
  local VM_NAME=$1
  local MAX_RETRIES=60
  local INTERVAL=3

  for i in $(seq 1 $MAX_RETRIES); do
    VM_IP=$(tart ip $VM_NAME 2>/dev/null)
    if [ -n "$VM_IP" ]; then
      echo "$VM_IP"
      return 0
    fi
    sleep $INTERVAL
  done
  echo "TIMEOUT: $VM_NAME IP not assigned after $((MAX_RETRIES * INTERVAL))s"
  return 1
}

# 2. kubeconfig 서버 주소 자동 업데이트
update_kubeconfig() {
  local CLUSTER=$1
  local MASTER_IP=$(tart ip ${CLUSTER}-master)
  if [ -n "$MASTER_IP" ]; then
    sed -i '' "s|server: https://.*:6443|server: https://${MASTER_IP}:6443|" \
      kubeconfig/${CLUSTER}.yaml
    echo "Updated kubeconfig for $CLUSTER -> $MASTER_IP"
  fi
}

# 3. 부팅 후 전체 kubeconfig 업데이트
for cluster in platform dev staging prod; do
  update_kubeconfig $cluster
done

# 4. /etc/hosts 자동 갱신 (선택사항)
for vm in dev-master dev-worker1 platform-master platform-worker1 platform-worker2 \
          staging-master staging-worker1 prod-master prod-worker1 prod-worker2; do
  IP=$(tart ip $vm 2>/dev/null)
  if [ -n "$IP" ]; then
    echo "$IP $vm"
  fi
done | sudo tee -a /etc/hosts
```

#### 예방 대책 (Prevention)
- `boot.sh` 스크립트에 IP 대기 및 kubeconfig 업데이트 로직 포함
- VM을 순차적으로 시작하여 DHCP 경합 최소화
- `/Users/ywlee/sideproejct/tart-infra/scripts/lib/vm.sh`의 `vm_wait_for_ip()` 함수 활용
- 장기적으로 VM 내부에서 netplan static IP 설정 고려

#### 관련 파일
- `/Users/ywlee/sideproejct/tart-infra/scripts/lib/vm.sh`
- `/Users/ywlee/sideproejct/tart-infra/scripts/boot/01-start-vms.sh`

---

### ISSUE-004: Elasticsearch nori 플러그인 ARM64 지원

**날짜**: 데이터 계층 구축 시
**심각도**: High
**상태**: Resolved
**영향 범위**: search-service (검색 서비스)

#### 현상 (Symptom)
- Elasticsearch Pod이 `CrashLoopBackOff` 상태
- nori 플러그인 설치 시 아키텍처 호환성 오류
- 또는 플러그인은 설치되었지만 분석기 사용 시 오류 발생

```
java.lang.UnsatisfiedLinkError: ... cannot open shared object file
```

또는 initContainer 로그에서:
```
ERROR: Unknown plugin analysis-nori
```

#### 원인 (Root Cause)
- Elasticsearch 7.x 이하 버전에서는 nori 플러그인의 JNI 네이티브 라이브러리가 ARM64를 지원하지 않음
- Elasticsearch 8.x는 공식 ARM64 이미지와 함께 nori 플러그인도 ARM64 지원
- initContainer에서 플러그인 설치 시 볼륨 마운트가 올바르게 설정되지 않으면 플러그인이 유실됨
- bitnami/elasticsearch 이미지와 docker.elastic.co 이미지의 디렉토리 구조가 다름

#### 해결 방법 (Resolution)

```bash
# 1. Elasticsearch 8.x 이상 사용 (ARM64 공식 지원)
# bitnami/elasticsearch:8.17.0-debian-12-r0 이미지 사용

# 2. Helm values에서 initContainer로 nori 플러그인 설치
# data/elasticsearch/values-dev.yaml:
extraInitContainers:
  - name: install-plugins
    image: "bitnami/elasticsearch:8.17.0-debian-12-r0"
    command:
      - sh
      - -c
      - |
        bin/elasticsearch-plugin install --batch analysis-nori
        bin/elasticsearch-plugin install --batch analysis-icu
    volumeMounts:
      - name: plugins
        mountPath: /opt/bitnami/elasticsearch/plugins

extraVolumes:
  - name: plugins
    emptyDir: {}

extraVolumeMounts:
  - name: plugins
    mountPath: /opt/bitnami/elasticsearch/plugins

# 3. 설치 후 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec elasticsearch-master-0 -- bin/elasticsearch-plugin list
# 출력에 analysis-nori 포함 확인

# 4. nori 분석기 동작 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec elasticsearch-master-0 -- curl -s -X POST "localhost:9200/_analyze" \
  -H 'Content-Type: application/json' \
  -d '{"analyzer":"nori","text":"한국어 형태소 분석기 테스트"}'
```

#### 예방 대책 (Prevention)
- Elasticsearch 8.x 이상만 사용
- `bitnami/elasticsearch` 이미지 사용 (디렉토리 경로: `/opt/bitnami/elasticsearch/`)
- Helm values에서 이미지 태그를 명시적으로 지정
- CI에서 nori 분석기 테스트 자동화
- `02-data-layer.md` 문서의 설치 절차를 그대로 따라할 것

---

### ISSUE-005: RabbitMQ 메모리 제한으로 인한 Flow Control

**날짜**: 부하 테스트 중
**심각도**: High
**상태**: Resolved
**영향 범위**: 전체 이벤트 기반 통신

#### 현상 (Symptom)
- RabbitMQ가 모든 퍼블리셔의 연결을 차단 (block/flow control)
- Management UI에 `Memory alarm` 경고 표시
- 서비스 로그에 연결 차단 메시지:

```
AMQP connection blocked: low on memory
CONNECTION_FORCED - broker forced connection closure with reason 'shutdown'
```

- 주문 생성 후 결제/배송 이벤트가 전달되지 않음
- `rabbitmqctl list_alarms` 출력에 `{resource_limit_exceeded, memory}` 표시

#### 원인 (Root Cause)
- RabbitMQ의 `vm_memory_high_watermark`가 기본값 0.4 (전체 메모리의 40%)
- Kubernetes의 resource limits (예: 1Gi)가 RabbitMQ 실제 메모리 사용량보다 낮게 설정
- RabbitMQ는 cgroup의 메모리 제한이 아니라 시스템 전체 메모리를 기준으로 워터마크 계산
- 메시지 소비 속도보다 생산 속도가 빨라 큐에 메시지가 적체
- 큐에 `x-max-length` 설정이 없어 무제한 메시지 축적

#### 해결 방법 (Resolution)

```yaml
# 1. Kubernetes resource limits 조정
resources:
  requests:
    cpu: 250m
    memory: 512Mi
  limits:
    cpu: 1000m
    memory: 2Gi  # 기존 1Gi -> 2Gi로 증가

# 2. RabbitMQ 메모리 설정 조정
configuration: |-
  # 메모리 워터마크를 60%로 설정
  vm_memory_high_watermark.relative = 0.6
  # 페이징 시작 비율
  vm_memory_high_watermark_paging_ratio = 0.8
  # 디스크 여유 공간 제한
  disk_free_limit.absolute = 500MB

# 3. 큐에 x-max-length 및 TTL 설정 추가
# definitions.json의 각 큐 arguments:
"arguments": {
  "x-max-length": 100000,
  "x-message-ttl": 86400000,
  "x-dead-letter-exchange": "ecommerce.dlx",
  "x-dead-letter-routing-key": "dlx.order"
}
```

```bash
# 4. 현재 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl status | grep -A 5 "Memory"

kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_alarms

# 5. 적체된 큐 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_queues -p / \
  name messages message_bytes
```

#### 예방 대책 (Prevention)
- 모든 큐에 `x-max-length`와 `x-message-ttl` 설정
- DLX (Dead Letter Exchange) 설정으로 실패 메시지 별도 관리
- Prometheus 알림 규칙 추가: `rabbitmq_queue_messages > 10000`
- 컨슈머 `prefetch_count` 조정 (기본 10)
- 부하 테스트 전 RabbitMQ 메모리 여유 사전 확인
- resource limits와 vm_memory_high_watermark 간 정합성 확인

---

### ISSUE-006: Cilium eBPF 호환성 (Tart VM 커널)

**날짜**: Cilium 설치 시
**심각도**: Critical
**상태**: Resolved
**영향 범위**: 전체 클러스터 네트워킹

#### 현상 (Symptom)
- Cilium DaemonSet Pod이 `Init:CrashLoopBackOff` 상태
- `cilium status`에서 BPF 프로그램 로드 실패
- Pod 간 통신 완전 불가 (CNI가 동작하지 않음)

```
level=fatal msg="failed to start: daemon creation failed: failed to init BPF programs"
```

또는:
```
level=fatal msg="failed to start: daemon creation failed: eBPF host reachable services:
unable to load program"
```

#### 원인 (Root Cause)
- Tart VM의 Ubuntu 이미지 커널에서 특정 eBPF 기능이 기본 비활성화
- `CONFIG_BPF_SYSCALL`, `CONFIG_BPF_JIT`, `CONFIG_HAVE_EBPF_JIT` 등 커널 옵션 필요
- Cilium의 `kubeProxyReplacement=true` 옵션 사용 시 추가 eBPF 기능 필요
- 필요한 커널 모듈(`br_netfilter`, `ip_tables`, `xt_conntrack` 등)이 로드되지 않음

#### 해결 방법 (Resolution)

```bash
# 1. 커널 eBPF 지원 확인 (VM 내부에서)
ssh admin@$(tart ip dev-master)
uname -r  # 5.10 이상 필요
cat /boot/config-$(uname -r) | grep BPF
# CONFIG_BPF=y, CONFIG_BPF_SYSCALL=y, CONFIG_BPF_JIT=y 확인

# 2. 필요한 커널 모듈 로드
sudo modprobe br_netfilter
sudo modprobe overlay
sudo modprobe ip_tables
sudo modprobe xt_conntrack
sudo modprobe ip_vs
sudo modprobe ip_vs_rr
sudo modprobe ip_vs_wrr
sudo modprobe ip_vs_sh
sudo modprobe nf_conntrack

# 3. 부팅 시 자동 로드 설정
cat <<EOF | sudo tee /etc/modules-load.d/k8s.conf
overlay
br_netfilter
ip_tables
xt_conntrack
ip_vs
ip_vs_rr
ip_vs_wrr
ip_vs_sh
nf_conntrack
EOF

# 4. sysctl 설정
cat <<EOF | sudo tee /etc/sysctl.d/k8s.conf
net.bridge.bridge-nf-call-iptables  = 1
net.bridge.bridge-nf-call-ip6tables = 1
net.ipv4.ip_forward                 = 1
EOF
sudo sysctl --system

# 5. Cilium 설치 (호환 옵션 포함)
helm install cilium cilium/cilium \
  --namespace kube-system \
  --set kubeProxyReplacement=true \
  --set k8sServiceHost=$MASTER_IP \
  --set k8sServicePort=6443 \
  --set bpf.masquerade=true \
  --set operator.replicas=1 \
  --set ipam.mode=kubernetes \
  --set hubble.enabled=true \
  --set hubble.relay.enabled=true

# 6. 문제 지속 시 kube-proxy 대체를 비활성화하여 호환 모드로 실행
helm install cilium cilium/cilium \
  --namespace kube-system \
  --set kubeProxyReplacement=false \
  --set bpf.masquerade=false
```

#### 예방 대책 (Prevention)
- 골든 이미지에 필요한 커널 모듈 사전 로드 및 `/etc/modules-load.d/k8s.conf` 설정
- Phase 2 (`02-prepare-nodes.sh`)에서 커널 모듈 로드 자동화
- Cilium 버전과 커널 버전 호환성 매트릭스 확인
- Tart VM 베이스 이미지 업데이트 시 eBPF 호환성 재확인
- `cilium connectivity test` 실행으로 사전 검증

#### 관련 파일
- `/Users/ywlee/sideproejct/tart-infra/scripts/install/02-prepare-nodes.sh`
- `/Users/ywlee/sideproejct/tart-infra/scripts/install/06-install-cilium.sh`
- `/Users/ywlee/sideproejct/tart-infra/manifests/cilium-values.yaml`

---

### ISSUE-007: PostgreSQL WAL 디스크 사용량 초과

**날짜**: 장기 운영 중
**심각도**: High
**상태**: Resolved
**영향 범위**: PostgreSQL 인스턴스 (ecommerce-data 네임스페이스)

#### 현상 (Symptom)
- PostgreSQL PVC 디스크 사용량이 80% 이상
- PostgreSQL 로그에 공간 부족 오류:

```
PANIC: could not write to file "pg_wal/xlogtemp.XXXX": No space left on device
```

- 트랜잭션 처리 속도 저하
- 새로운 데이터 삽입 실패
- `df -h` 결과 `/bitnami/postgresql` 파티션 사용률 95%+

#### 원인 (Root Cause)
- WAL (Write-Ahead Log) 파일이 누적되어 디스크 공간 소진
- `max_wal_size` 설정이 기본값(1GB)으로 체크포인트 간격이 길어 WAL 파일 보관 기간 증가
- 결제 서비스의 높은 write 빈도로 WAL 생성 속도가 빠름
- 백업이나 복제가 설정되어 있지 않아도 체크포인트 전까지 WAL 파일이 보관됨
- PVC 크기가 10GB로 상대적으로 작음

#### 해결 방법 (Resolution)

```bash
# 1. 현재 WAL 크기 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c \
  "SELECT pg_size_pretty(sum(size)) as total_wal_size FROM pg_ls_waldir();"

# 2. 디스크 사용량 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec postgresql-0 -- df -h /bitnami/postgresql

# 3. 강제 체크포인트 실행 (WAL 정리)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c "CHECKPOINT;"

# 4. postgresql.conf 설정 조정
# Helm values에서:
primary:
  configuration: |-
    max_wal_size = 1GB
    min_wal_size = 80MB
    wal_compression = on
    checkpoint_completion_target = 0.9
    checkpoint_timeout = 10min

# 5. PVC 크기 확장 (동적 프로비저닝 지원 시)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  patch pvc data-postgresql-0 -p '{"spec":{"resources":{"requests":{"storage":"20Gi"}}}}'

# 6. 테이블 크기 상위 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -d order_db -c \
  "SELECT relname, pg_size_pretty(pg_total_relation_size(relid))
   FROM pg_catalog.pg_statio_user_tables
   ORDER BY pg_total_relation_size(relid) DESC LIMIT 10;"
```

#### 예방 대책 (Prevention)
- `wal_compression = on` 활성화하여 WAL 파일 크기 감소
- PVC 크기를 충분히 설정 (최소 20GB 권장)
- Prometheus 알림 규칙 추가: 디스크 사용량 80% 초과 시 경고
- VACUUM CronJob 설정 (매일 새벽 4시)
- 정기 백업으로 불필요한 WAL 파일 자동 정리

```yaml
# VACUUM CronJob 예시
apiVersion: batch/v1
kind: CronJob
metadata:
  name: postgresql-vacuum
  namespace: ecommerce-data
spec:
  schedule: "0 4 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: vacuum
            image: postgres:16-alpine
            env:
            - name: PGPASSWORD
              value: "changeme-postgres"
            command: ["psql", "-h", "postgresql", "-U", "postgres", "-c", "VACUUM ANALYZE;"]
          restartPolicy: OnFailure
```

---

### ISSUE-008: Helm chart 의존성 충돌

**날짜**: 서비스 배포 시
**심각도**: Medium
**상태**: Resolved
**영향 범위**: Helm 기반 배포 전반

#### 현상 (Symptom)
- `helm install` 또는 `helm upgrade` 실행 시 오류:

```
Error: UPGRADE FAILED: another operation (install/upgrade/rollback) is in progress
```

또는:
```
Error: rendered manifests contain a resource that already exists.
Unable to continue with install: existing resource conflict
```

- Helm release가 `pending-install` 또는 `failed` 상태에서 멈춤
- `helm list -a`에서 비정상 상태의 release 확인

#### 원인 (Root Cause)
- 이전 `helm install/upgrade` 명령이 비정상 종료(타임아웃, Ctrl+C 등)되어 Helm release가 불완전한 상태
- 동일한 이름의 리소스가 다른 Helm release 또는 수동 `kubectl apply`로 이미 생성됨
- 여러 Helm chart가 동일한 CRD(예: ServiceMonitor)를 설치하려고 시도
- Helm release 상태를 저장하는 Secret이 손상됨

#### 해결 방법 (Resolution)

```bash
# 1. Helm release 상태 확인
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce list -a
# STATUS가 'pending-install', 'pending-upgrade', 'failed' 확인

# 2-A. 실패한 release 삭제 후 재설치
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce uninstall <release-name>

# 2-B. release가 삭제되지 않으면 Secret 직접 삭제
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  delete secret -l owner=helm,name=<release-name>

# 3. 리소스 충돌 시: 기존 리소스에 Helm 어노테이션 추가 (adopt)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce annotate <resource-type> <resource-name> \
  meta.helm.sh/release-name=<release-name> \
  meta.helm.sh/release-namespace=ecommerce --overwrite
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce label <resource-type> <resource-name> \
  app.kubernetes.io/managed-by=Helm --overwrite

# 4. CRD 충돌: CRD를 Helm 외부에서 관리
kubectl apply --server-side -f <crd-manifest-url>
# Helm chart에서 CRD 설치 비활성화
helm install <release> <chart> --set crds.install=false

# 5. 정상 설치
helm upgrade --install <release> <chart> \
  --kubeconfig kubeconfig/dev.yaml \
  --namespace ecommerce \
  -f values.yaml \
  --wait --timeout 300s --atomic
```

#### 예방 대책 (Prevention)
- `helm upgrade --install` 패턴 사용 (install과 upgrade 통합)
- `--wait --timeout 300s` 옵션으로 타임아웃 설정
- `--atomic` 옵션으로 실패 시 자동 롤백
- `helm install` 전에 항상 `helm list -a`로 기존 release 확인
- ArgoCD를 통한 배포로 직접 Helm 명령 사용 최소화
- 수동 `kubectl apply`와 Helm 관리 리소스 혼용 금지
- CRD는 Helm chart와 별도로 관리

---

### ISSUE-009: 문서-코드 간 Credential 전면 불일치

**날짜**: 2026-03-18
**심각도**: Critical
**상태**: Resolved
**영향 범위**: 전체 문서 (docs/02-data-layer.md, docs/03-services.md, docs/04-deployment.md, docs/07-troubleshooting.md)

#### 현상 (Symptom)
- 문서의 설치/연결 가이드를 그대로 따라하면 인증 실패로 서비스 접속 불가
- 문서에 기재된 비밀번호와 실제 `values.yaml` 파일의 비밀번호가 다름
- `docker-compose.yml` 예시, Helm values 예시, Python 코드 예시 등 모든 곳의 credential이 불일치

```
# 문서에 적힌 값 (실제 동작 안 함)
POSTGRES_PASSWORD=ecommerce-admin-2024
REDIS_PASSWORD=redis-ecommerce-2024
RABBITMQ_PASSWORD=rabbitmq-ecommerce-2024

# 실제 values.yaml 값
POSTGRES_PASSWORD=changeme-postgres
REDIS_PASSWORD=changeme-redis
RABBITMQ_PASSWORD=changeme-rabbitmq
```

#### 원인 (Root Cause)
- 초기 문서 작성 시 임시 비밀번호 사용
- 이후 `values.yaml`을 보안 모범 사례에 맞게 `changeme-*` 패턴으로 변경
- 문서가 코드 변경에 동기화되지 않음
- PostgreSQL 사용자도 서비스별 개별 사용자(`user_svc` 등)에서 단일 관리 사용자(`ecommerce_admin`)로 변경됨

#### 해결 방법 (Resolution)

모든 문서 파일의 credential을 실제 `values.yaml` 기준으로 일괄 업데이트:

| 항목 | 변경 전 | 변경 후 |
|------|--------|--------|
| PostgreSQL 슈퍼유저 PW | `ecommerce-admin-2024` | `changeme-postgres` |
| PostgreSQL 앱 유저 | `user_svc`, `product_svc` 등 개별 | `ecommerce_admin` (단일) |
| Redis PW | `redis-ecommerce-2024` | `changeme-redis` |
| RabbitMQ 유저 | `ecommerce` | `ecommerce_admin` |
| RabbitMQ PW | `rabbitmq-ecommerce-2024` | `changeme-rabbitmq` |
| JWT Secret | `ecommerce-jwt-secret-2024` | `changeme-jwt-secret` |

수정 대상 파일:
- `docs/02-data-layer.md` — values 예시, 연결 테스트 명령, Python 코드 예시
- `docs/03-services.md` — config.py 예시, docker-compose, 로컬 개발 환경
- `docs/04-deployment.md` — 환경별 values 예시
- `docs/06-security.md` — Sealed Secret 예시
- `docs/07-troubleshooting.md` — 디버깅 명령어
- `docs/issues/ISSUE-LOG.md` — ISSUE-005, ISSUE-007의 예시 명령

#### 예방 대책 (Prevention)
- 문서에 비밀번호를 직접 기재하지 않고 `values.yaml` 파일 참조 형태 사용
- 비밀번호 변경 시 `grep -r "old-password" docs/` 로 문서 내 잔류 확인
- CI에서 문서 내 credential과 values.yaml의 credential 정합성 체크 자동화 고려

#### 관련 파일
- `data/postgresql/values.yaml`
- `data/redis/values.yaml`
- `data/rabbitmq/values.yaml`

---

### ISSUE-010: RabbitMQ 문서-설정 전면 불일치 (VHost, 큐 이름, DLX 타입)

**날짜**: 2026-03-18
**심각도**: Critical
**상태**: Resolved
**영향 범위**: docs/02-data-layer.md, docs/07-troubleshooting.md, docs/issues/ISSUE-LOG.md

#### 현상 (Symptom)
- 문서의 RabbitMQ 명령어를 실행하면 큐/vhost가 존재하지 않음
- `rabbitmqctl list_queues -p ecommerce` → vhost `ecommerce` 없음
- 문서에 적힌 `order_queue` 등의 큐 이름이 실제와 다름

```
# 문서의 명령 (실패)
rabbitmqctl list_queues -p ecommerce name messages
# Error: no vhost named "ecommerce"

# 실제 동작하는 명령
rabbitmqctl list_queues -p / name messages
```

#### 원인 (Root Cause)
- 문서 작성 시점과 실제 구현 시점에 설계가 변경됨
- 초기 설계: 전용 vhost `ecommerce`, 서비스 역할 기반 큐 이름 (`order_queue`)
- 최종 구현: 기본 vhost `/`, 이벤트 중심 큐 이름 (`order.events`)
- DLX도 `direct` 타입에서 `fanout`으로 변경 (단일 DLQ → 큐별 개별 DLQ)
- RabbitMQ 버전도 3.13에서 4.0으로 업그레이드됨

#### 해결 방법 (Resolution)

| 항목 | 변경 전 (문서) | 변경 후 (실제) |
|------|--------------|--------------|
| VHost | `ecommerce` | `/` |
| 큐 이름 규칙 | `{service}_queue` | `{domain}.events` |
| `order_queue` | → | `order.events` |
| `payment_queue` | → | `payment.events` |
| `product_queue` | → | `inventory.updates` |
| `delivery_queue` | → | `delivery.events` |
| `search_queue` | → | `search.index` |
| `notification_queue` | → | `notification.events` |
| `review_queue` | → | (삭제됨) |
| `dead_letter_queue` (단일) | → | 큐별 개별 DLQ (`order.events.dlq` 등) |
| DLX 타입 | `direct` | `fanout` |
| RabbitMQ 버전 | 3.13 | 4.0.5 |

수정 대상: `docs/02-data-layer.md` (definitions, 구조도, Exchange/Queue 테이블 전면 재작성), `docs/00-overview.md` (통신 방식 큐 이름), `docs/07-troubleshooting.md` (vhost 명령), ISSUE-005 (vhost 명령)

#### 예방 대책 (Prevention)
- `data/rabbitmq/definitions.json`을 단일 소스로 지정하고, 문서는 이를 참조
- 큐 추가/변경 시 definitions.json과 문서의 Exchange/Queue 테이블을 동시 업데이트
- 토폴로지 변경 시 ISSUE-LOG에 기록

#### 관련 파일
- `data/rabbitmq/definitions.json`
- `data/rabbitmq/values.yaml`

---

### ISSUE-011: Elasticsearch Helm Chart 종류 불일치 (elastic vs bitnami)

**날짜**: 2026-03-18
**심각도**: High
**상태**: Resolved
**영향 범위**: docs/02-data-layer.md, docs/issues/ISSUE-LOG.md (ISSUE-004)

#### 현상 (Symptom)
- 문서의 Helm 설치 명령 실행 시 values.yaml 키가 맞지 않아 설치 실패
- 이미지 경로, 플러그인 설치 경로가 달라 nori 플러그인 설치 실패

```
# 문서 (elastic 공식 차트 기준)
helm repo add elastic https://helm.elastic.co
image: "docker.elastic.co/elasticsearch/elasticsearch:8.15.3"
# 플러그인 경로: /usr/share/elasticsearch/plugins

# 실제 (bitnami 차트 기준)
helm repo add bitnami https://charts.bitnami.com/bitnami
image: bitnami/elasticsearch:8.17.0-debian-12-r0
# 플러그인 경로: /opt/bitnami/elasticsearch/plugins
```

#### 원인 (Root Cause)
- 문서는 Elastic 공식 Helm chart 기준으로 작성
- 실제 구현에서는 Bitnami chart로 변경 (다른 데이터 서비스와 통일, ARM64 호환성 우수)
- Bitnami chart는 디렉토리 구조, values.yaml 키 이름, 이미지 경로가 모두 다름
- 리소스 사양도 변경: JVM 힙 1g → 512m, CPU/메모리 하향

#### 해결 방법 (Resolution)

| 항목 | 변경 전 | 변경 후 |
|------|--------|--------|
| Helm repo | `elastic/elasticsearch` | `bitnami/elasticsearch` |
| 이미지 | `docker.elastic.co/…:8.15.3` | `bitnami/elasticsearch:8.17.0-debian-12-r0` |
| 플러그인 경로 | `/usr/share/elasticsearch/` | `/opt/bitnami/elasticsearch/` |
| JVM 힙 | `-Xmx1g -Xms1g` | `-Xms512m -Xmx512m` |
| CPU limits | `1000m` | `500m` |
| Memory limits | `2Gi` | `1Gi` |

수정 대상: `docs/02-data-layer.md` (values 구조 전면 재작성), ISSUE-004 (이미지/경로 수정)

#### 예방 대책 (Prevention)
- 모든 데이터 서비스는 Bitnami chart 사용으로 통일 (PostgreSQL, Redis, RabbitMQ, Elasticsearch)
- chart 변경 시 문서의 설치 명령, values 구조, 경로를 함께 업데이트
- `helm lint`으로 values.yaml 유효성 검증

#### 관련 파일
- `data/elasticsearch/values.yaml`
- `data/elasticsearch/product-index-template.json`

---

### ISSUE-012: 기술 스택 문서 혼란 (Jenkins/Istio 유령 참조)

**날짜**: 2026-03-18
**심각도**: High
**상태**: Resolved
**영향 범위**: docs/00-overview.md, docs/01-infrastructure.md, docs/04-deployment.md

#### 현상 (Symptom)
- `00-overview.md`에서 Jenkins, Istio를 핵심 기술 스택으로 명시
- 실제로는 Jenkins 설정 파일 없음, Istio 설정 파일 없음
- 초보자가 문서를 따라하면 존재하지 않는 Jenkins/Istio를 설치하려고 시도
- Canary 배포 가이드가 Istio VirtualService 기반으로 작성되어 실행 불가

#### 원인 (Root Cause)
- 프로젝트 초기 설계에서 CI/CD를 Jenkins로 계획
- 이후 GitHub Actions으로 전환했으나 문서가 업데이트되지 않음
- Istio Service Mesh도 초기 계획에 있었으나, Cilium NetworkPolicy만으로 충분하여 구현하지 않음
- Canary 배포 문서는 향후 Istio 도입 시나리오로 작성한 것이나 이 구분이 명확하지 않았음

#### 해결 방법 (Resolution)

**Jenkins → GitHub Actions:**
- `00-overview.md`: 핵심 목표, 기술 스택 테이블, 아키텍처 다이어그램, platform 배치도, namespace 테이블에서 Jenkins → GitHub Actions 변경
- `01-infrastructure.md`: Phase 8 설명 업데이트

**Istio 제거:**
- `00-overview.md`: 핵심 목표에서 Istio 제거, 아키텍처 다이어그램에서 `Istio Service Mesh` → `Cilium CNI`, 기술 스택 테이블에서 Istio 행 삭제, namespace에서 `istio-system` 삭제
- `04-deployment.md`: Canary 배포 섹션에 "Istio 미설치 환경에서는 kubectl rollout 활용" 안내 추가

#### 예방 대책 (Prevention)
- 기술 스택 변경 시 `docs/00-overview.md`의 기술 스택 테이블을 반드시 함께 업데이트
- 미구현 기능은 "향후 과제" 섹션에 별도 분리 (`10-확장-과제-및-다음-단계.md` 참고)
- README.md와 00-overview.md의 기술 스택 목록이 일치하는지 정기 검토

#### 관련 파일
- `docs/00-overview.md`
- `docs/04-deployment.md`
- `.github/workflows/ci.yaml`

---

### ISSUE-013: Harbor Registry URL 3곳 불일치

**날짜**: 2026-03-18
**심각도**: Medium
**상태**: Resolved
**영향 범위**: .github/workflows/ci.yaml, docs/03-services.md, docs/04-deployment.md

#### 현상 (Symptom)
- CI 파이프라인, 서비스 가이드, 배포 가이드에서 각각 다른 Harbor URL 사용
- 이미지 빌드/푸시/배포 시 레지스트리 주소가 일치하지 않아 이미지를 찾을 수 없음

```
# 3곳에서 각각 다른 URL:
.github/workflows/ci.yaml:  harbor.platform.local:30002/ecommerce
docs/03-services.md:        harbor.ecommerce.local/ecommerce/  (포트 없음)
docs/04-deployment.md:      harbor.ecommerce.local:30443/ecommerce/
```

#### 원인 (Root Cause)
- Harbor의 실제 NodePort는 30443 (`platform/harbor/values.yaml`에 정의)
- CI yaml은 별도 수정 과정에서 잘못된 호스트명과 포트 기재
- 03-services.md는 포트 번호 누락

#### 해결 방법 (Resolution)
- 모든 곳을 `harbor.ecommerce.local:30443/ecommerce/` 로 통일
- CI yaml의 `REGISTRY` 환경변수 수정

#### 예방 대책 (Prevention)
- Harbor URL을 환경변수 또는 Makefile 변수로 단일 정의
- `grep -r "harbor" docs/ .github/` 로 일관성 확인

#### 관련 파일
- `platform/harbor/values.yaml`
- `.github/workflows/ci.yaml`

---

### ISSUE-014: PostgreSQL 문서 스키마와 실제 init-databases.sql 구조 불일치

**날짜**: 2026-03-18
**심각도**: High
**상태**: Resolved
**영향 범위**: docs/02-data-layer.md

#### 현상 (Symptom)
- 문서의 SQL 스키마를 그대로 실행하면 실제 서비스 코드와 호환되지 않음
- PK 컬럼명 불일치 (`id` vs `user_id`), UUID 함수 불일치, ENUM 미사용
- 실제에는 추가 테이블이 다수 존재 (문서에 없음)

#### 원인 (Root Cause)
- 문서는 초기 설계안의 단순화된 스키마
- `data/postgresql/init-databases.sql`은 실제 구현으로 진화 (ENUM 타입, 트리거, 추가 테이블)
- 주요 차이:
  - `uuid_generate_v4()` → `gen_random_uuid()` (PostgreSQL 13+ 내장 함수)
  - `VARCHAR` status → 도메인 ENUM 타입 (`order_status`, `payment_status` 등)
  - `TIMESTAMP WITH TIME ZONE` → `TIMESTAMPTZ` (동일하지만 표기 통일)
  - products에 `stock_quantity` 직접 저장 → `skus` + `inventory` 테이블 분리
  - 추가 테이블: `user_memberships`, `auth_tokens`, `skus`, `inventory`, `pricing_rules`, `deals`, `cart_items`, `order_state_history`, `transactions`, `shipping_methods`, `ratings`, `review_votes`, `notification_preferences`, `send_logs`

#### 해결 방법 (Resolution)
- `docs/02-data-layer.md`의 전체 스키마 섹션을 `init-databases.sql` 기반으로 재작성
- DB 구조도를 실제 테이블 목록에 맞게 업데이트

#### 예방 대책 (Prevention)
- `init-databases.sql`을 스키마의 단일 소스로 지정
- 스키마 변경 시 `init-databases.sql` 우선 수정, 문서는 이를 참조
- Alembic 마이그레이션 도입 후에는 마이그레이션 파일이 소스가 됨

#### 관련 파일
- `data/postgresql/init-databases.sql`

---

## 이슈 요약 테이블

| ID | 제목 | 심각도 | 상태 | 카테고리 |
|----|------|--------|------|---------|
| ISSUE-001 | Apple Silicon ARM64 호환성 | Critical | Resolved | 인프라 |
| ISSUE-002 | kubeadm cgroup v2 드라이버 불일치 | Critical | Resolved | 인프라 |
| ISSUE-003 | Tart VM 네트워크 브릿지 (DHCP/IP) | High | Resolved | 네트워크 |
| ISSUE-004 | Elasticsearch nori 플러그인 ARM64 | High | Resolved | 데이터 |
| ISSUE-005 | RabbitMQ 메모리 제한 Flow Control | High | Resolved | 데이터 |
| ISSUE-006 | Cilium eBPF 호환성 | Critical | Resolved | 네트워크 |
| ISSUE-007 | PostgreSQL WAL 디스크 사용량 | High | Resolved | 데이터 |
| ISSUE-008 | Helm chart 의존성 충돌 | Medium | Resolved | 배포 |
| ISSUE-009 | 문서-코드 Credential 전면 불일치 | Critical | Resolved | 문서 |
| ISSUE-010 | RabbitMQ 문서-설정 전면 불일치 | Critical | Resolved | 문서 |
| ISSUE-011 | Elasticsearch Helm Chart 종류 불일치 | High | Resolved | 문서 |
| ISSUE-012 | 기술 스택 Jenkins/Istio 유령 참조 | High | Resolved | 문서 |
| ISSUE-013 | Harbor Registry URL 3곳 불일치 | Medium | Resolved | 문서 |
| ISSUE-014 | PostgreSQL 스키마 문서-코드 불일치 | High | Resolved | 문서 |
| ISSUE-015 | Makefile Harbor Registry URL 불일치 | Medium | Resolved | 빌드 |
| ISSUE-016 | RabbitMQ 버전 표기 불일치 (3.13 → 4.0) | Low | Resolved | 문서 |

---

### ISSUE-015: Makefile Harbor Registry URL 불일치

**날짜**: 2026-03-18
**심각도**: Medium
**상태**: Resolved
**영향 범위**: Makefile

#### 현상 (Symptom)
- `Makefile`의 `REGISTRY` 기본값이 `harbor.platform.local:30002/ecommerce`로 설정되어 있음
- 실제 Harbor 설정(`platform/harbor/values.yaml`)은 `harbor.ecommerce.local:30443`

#### 원인 (Root Cause)
- ISSUE-013에서 `.github/workflows/ci.yaml`과 문서의 Harbor URL은 수정했으나, `Makefile`의 기본값은 누락

#### 해결 방법 (Resolution)
- `Makefile` 1행: `REGISTRY ?= harbor.platform.local:30002/ecommerce` → `REGISTRY ?= harbor.ecommerce.local:30443/ecommerce`

#### 예방 대책 (Prevention)
- Harbor URL 변경 시 grep으로 전체 프로젝트 검색: `grep -r "harbor.*local" --include="*.yaml" --include="Makefile" --include="*.yml"`

#### 관련 파일
- `Makefile`

---

### ISSUE-016: RabbitMQ 버전 표기 불일치

**날짜**: 2026-03-18
**심각도**: Low
**상태**: Resolved
**영향 범위**: README.md, blog/README.md

#### 현상 (Symptom)
- `README.md`와 `blog/README.md`에서 RabbitMQ 버전이 `3.13`으로 표기
- 실제 설치 버전(`data/rabbitmq/values.yaml`)은 `4.0.5`

#### 원인 (Root Cause)
- 초기 설계 시 RabbitMQ 3.13 기준이었으나, 이후 Bitnami 차트에서 4.0.5로 업그레이드
- README 파일들의 버전 표기가 업데이트되지 않음

#### 해결 방법 (Resolution)
- `README.md` 기술 스택 테이블: `RabbitMQ 3.13` → `RabbitMQ 4.0`
- `blog/README.md` 프로젝트 정보 테이블: `RabbitMQ 3.13` → `RabbitMQ 4.0`

#### 예방 대책 (Prevention)
- 데이터 레이어 버전 변경 시 `grep -r "RabbitMQ [0-9]"` 등으로 전체 버전 표기 검색

#### 관련 파일
- `README.md`
- `blog/README.md`

---

## 이슈 추가 가이드

새로운 이슈를 기록할 때:

1. 위의 **이슈 기록 템플릿**을 복사
2. `ISSUE-XXX`의 번호를 순차적으로 부여 (다음: ISSUE-017)
3. 현상을 재현 가능하게 기술 (오류 메시지, 로그 포함)
4. 원인은 가능한 한 근본 원인(root cause)까지 파악
5. 해결 방법은 복사-붙여넣기로 실행 가능하도록 명령어 포함
6. 예방 대책은 자동화 가능한 방안 우선 기록
7. **이슈 요약 테이블** 업데이트
