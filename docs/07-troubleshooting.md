# 07. 트러블슈팅 가이드

## 1. 일반적인 문제 해결 가이드

### 1.1 디버깅 프레임워크 (6단계)

```
1. 현상 확인 (Symptom)     → 무엇이 잘못되었나?
2. 범위 파악 (Scope)       → 어디까지 영향을 받는가?
3. 최근 변경 확인 (Change) → 무엇이 바뀌었나?
4. 가설 수립 (Hypothesis)  → 왜 발생했나?
5. 검증 (Verification)     → 가설을 증명할 수 있는가?
6. 해결 (Resolution)       → 어떻게 고치나?
```

### 1.2 헬스체크 순서

```bash
# 1. VM 레벨
for vm in platform-master platform-worker1 platform-worker2 \
          dev-master dev-worker1 staging-master staging-worker1 \
          prod-master prod-worker1 prod-worker2; do
  echo "$vm: $(tart ip $vm 2>/dev/null || echo 'NOT RUNNING')"
done

# 2. 노드 레벨
for cluster in platform dev staging prod; do
  echo "=== $cluster ==="
  kubectl --kubeconfig kubeconfig/${cluster}.yaml get nodes -o wide 2>/dev/null || echo "UNREACHABLE"
done

# 3. Pod 레벨
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pods
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data get pods

# 4. 서비스 레벨
declare -A SVC_PORTS=(
  [user]=8001 [product]=8002 [order]=8003 [payment]=8004
  [delivery]=8005 [search]=8006 [review]=8007 [notification]=8008
)
for svc in "${!SVC_PORTS[@]}"; do
  PORT=${SVC_PORTS[$svc]}
  STATUS=$(kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
    exec deploy/${svc}-service -- curl -s http://localhost:${PORT}/health 2>/dev/null || echo "FAIL")
  echo "${svc}-service: $STATUS"
done

# 5. 데이터 계층 레벨
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec postgresql-0 -- pg_isready -U postgres
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis PING
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl status | head -5
```

---

## 2. 서비스별 디버깅 방법

### 2.1 서비스 상태 확인

```bash
# Pod 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pods -l app=user-service

# Pod 상세 정보 (이벤트 포함)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce describe pod -l app=user-service

# 로그 확인 (실시간)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs -l app=user-service -f

# 이전 컨테이너 로그 (크래시 후)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs -l app=user-service --previous

# Istio sidecar 로그
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs -l app=user-service -c istio-proxy

# Pod에 직접 접속
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec -it deploy/user-service -- /bin/sh
```

### 2.2 서비스 간 통신 디버깅

```bash
# order-service에서 product-service로 직접 호출 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/order-service -- curl -s http://product-service.ecommerce.svc.cluster.local:8002/health

# DNS 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/order-service -- nslookup product-service.ecommerce.svc.cluster.local

# 타임아웃 포함 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/order-service -- curl -sv --max-time 5 http://product-service:8002/api/v1/products
```

### 2.3 CrashLoopBackOff 디버깅

```bash
# 1. 로그 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs <pod-name> --previous

# 2. 이벤트 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce describe pod <pod-name> | grep -A 20 "Events:"

# 3. 리소스 부족 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  top pods -l app=user-service

# 4. OOMKilled 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get pod <pod-name> \
  -o jsonpath='{.status.containerStatuses[*].lastState.terminated.reason}'

# 5. 디버그 컨테이너로 진입
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  debug <pod-name> -it --image=busybox:latest
```

### 2.4 ImagePullBackOff 디버깅

```bash
# 이벤트 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce describe pod <pod-name> | grep "Failed to pull"

# Harbor 접근 가능 여부 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  run test-pull --rm -it --image=busybox -- wget -qO- http://<harbor-ip>:30443/api/v2.0/health

# imagePullSecret 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get secrets harbor-cred -o jsonpath='{.data.\.dockerconfigjson}' | base64 -d

# containerd에서 직접 pull 테스트 (워커 노드 SSH)
ssh admin@$(tart ip dev-worker1)
sudo crictl pull <harbor-ip>:30443/ecommerce/user-service:1.0.0
```

---

## 3. 데이터베이스 문제

### 3.1 PostgreSQL 연결 실패

```bash
# Pod 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data get pods -l app.kubernetes.io/name=postgresql

# PostgreSQL 로그
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data logs postgresql-0

# 연결 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- pg_isready -U postgres

# 최대 연결 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c "SELECT count(*) FROM pg_stat_activity;"

kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c "SHOW max_connections;"

# 연결 상태별 분포
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c \
  "SELECT state, count(*) FROM pg_stat_activity GROUP BY state;"

# 오래 실행 중인 쿼리 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c \
  "SELECT pid, now() - pg_stat_activity.query_start AS duration, query, state
   FROM pg_stat_activity
   WHERE state != 'idle' AND query_start IS NOT NULL
   ORDER BY duration DESC LIMIT 10;"
```

### 3.2 PostgreSQL 디스크 사용량 (WAL)

```bash
# 디스크 사용량 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec postgresql-0 -- df -h /bitnami/postgresql

# WAL 크기 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c "SELECT pg_size_pretty(sum(size)) FROM pg_ls_waldir();"

# WAL 정리 (주의: 복제 중이 아닐 때만)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c "CHECKPOINT;"

# 테이블 크기 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -d order_db -c \
  "SELECT relname AS table, pg_size_pretty(pg_total_relation_size(relid)) AS size
   FROM pg_catalog.pg_statio_user_tables
   ORDER BY pg_total_relation_size(relid) DESC LIMIT 10;"
```

### 3.3 PostgreSQL 락 문제

```bash
# 현재 락 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -d order_db -c \
  "SELECT l.pid, l.locktype, l.mode, l.granted, a.query
   FROM pg_locks l
   JOIN pg_stat_activity a ON l.pid = a.pid
   WHERE NOT l.granted;"

# 데드락 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c \
  "SELECT * FROM pg_stat_activity WHERE wait_event_type = 'Lock';"

# 블로킹 쿼리 종료
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec -it postgresql-0 -- psql -U postgres -c \
  "SELECT pg_terminate_backend(<PID>);"
```

### 3.4 Redis 문제

```bash
# Redis 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis INFO

# 메모리 사용량
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis INFO memory

# 슬로우 로그
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis SLOWLOG GET 10

# 키 수 확인 (DB별)
for db in $(seq 0 8); do
  COUNT=$(kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
    exec redis-master-0 -- redis-cli -a changeme-redis -n $db DBSIZE 2>/dev/null)
  echo "DB $db: $COUNT"
done

# 큰 키 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis --bigkeys

# 연결 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec redis-master-0 -- redis-cli -a changeme-redis INFO clients
```

---

## 4. 네트워크 문제

### 4.1 DNS 문제

```bash
# CoreDNS 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system get pods -l k8s-app=kube-dns

# DNS 해석 테스트
kubectl --kubeconfig kubeconfig/dev.yaml run dns-test --rm -it --image=busybox -- \
  nslookup product-service.ecommerce.svc.cluster.local

# CoreDNS 로그 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system logs -l k8s-app=kube-dns

# /etc/resolv.conf 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/user-service -- cat /etc/resolv.conf
```

### 4.2 Cilium 네트워크 문제

```bash
# Cilium 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  exec ds/cilium -- cilium status

# Cilium 엔드포인트 목록
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  exec ds/cilium -- cilium endpoint list

# 연결 추적 테이블 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  exec ds/cilium -- cilium bpf ct list global | head -20

# 네트워크 정책 확인
kubectl --kubeconfig kubeconfig/dev.yaml get ciliumnetworkpolicies -A

# 드롭된 패킷 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  exec ds/cilium -- cilium monitor --type drop

# Hubble로 차단된 트래픽 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n kube-system \
  port-forward svc/hubble-relay 4245:80 &
hubble observe --verdict DROPPED -n ecommerce
```

### 4.3 Ingress 문제

```bash
# Ingress 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ingress-nginx get pods
kubectl --kubeconfig kubeconfig/dev.yaml get ingress -A

# NGINX Ingress 로그
kubectl --kubeconfig kubeconfig/dev.yaml -n ingress-nginx logs -l app.kubernetes.io/name=ingress-nginx

# Ingress 상세 정보
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce describe ingress ecommerce-ingress

# External IP 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ingress-nginx get svc

# 직접 요청 테스트
curl -H "Host: api.ecommerce.local" http://$(tart ip dev-worker1):30080/api/v1/users/health
```

### 4.4 Pod 간 통신 문제

```bash
# 동일 네임스페이스 내 통신 테스트
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/user-service -- curl -sv http://product-service:8002/health

# 크로스 네임스페이스 통신 테스트 (ecommerce -> ecommerce-data)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  exec deploy/user-service -- curl -sv telnet://postgresql.ecommerce-data.svc.cluster.local:5432

# 포트 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get svc
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get endpoints
```

---

## 5. 메시지큐 문제

### 5.1 RabbitMQ 연결 문제

```bash
# RabbitMQ Pod 상태
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data get pods -l app.kubernetes.io/name=rabbitmq

# RabbitMQ 로그
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data logs rabbitmq-0

# 연결 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_connections | wc -l

# 채널 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_channels | wc -l
```

### 5.2 메시지 적체 (Queue Backlog)

```bash
# 큐별 메시지 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_queues -p / \
  name messages consumers message_bytes

# 적체 원인 파악
# 1. 컨슈머가 없는 큐 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_queues -p / \
  name consumers | grep "0$"

# 2. 컨슈머 처리 속도 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_queues -p / \
  name messages_ready messages_unacknowledged

# 큐 퍼지 (주의: 메시지 유실)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl purge_queue -p / <queue_name>
```

### 5.3 DLQ (Dead Letter Queue) 처리

```bash
# DLQ 메시지 수 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_queues -p / \
  name messages | grep dead_letter

# DLQ 메시지 확인 (Management API)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- curl -s -u ecommerce_admin:changeme-rabbitmq \
  "http://localhost:15672/api/queues/%2F/dead_letter_queue/get" \
  -H 'Content-Type: application/json' \
  -d '{"count":5,"ackmode":"ack_requeue_false","encoding":"auto"}'

# DLQ 메시지 재처리 (수동)
# Python 스크립트로 DLQ에서 메시지를 읽어 원래 큐로 재발행
```

### 5.4 RabbitMQ 메모리 문제

```bash
# 메모리 사용량 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl status | grep -A 5 "Memory"

# 메모리 알람 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl list_alarms

# 메모리 워터마크 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  exec rabbitmq-0 -- rabbitmqctl eval 'vm_memory_monitor:get_memory_limit().'
```

---

## 6. 유용한 kubectl 명령어 모음

### 6.1 일반 명령어

```bash
# 모든 리소스 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get all

# 리소스 사용량 (CPU/Memory)
kubectl --kubeconfig kubeconfig/dev.yaml top nodes
kubectl --kubeconfig kubeconfig/dev.yaml top pods -n ecommerce --sort-by=cpu
kubectl --kubeconfig kubeconfig/dev.yaml top pods -n ecommerce --sort-by=memory

# 비정상 Pod만 보기
kubectl --kubeconfig kubeconfig/dev.yaml get pods -A --field-selector=status.phase!=Running

# 최근 이벤트 확인
kubectl --kubeconfig kubeconfig/dev.yaml get events -n ecommerce --sort-by='.lastTimestamp' | tail -20

# 특정 타입 이벤트만 보기
kubectl --kubeconfig kubeconfig/dev.yaml get events -n ecommerce --field-selector type=Warning
```

### 6.2 디버깅 명령어

```bash
# Pod 로그 (여러 Pod의 로그 동시 확인)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce logs -l app.kubernetes.io/part-of=ecommerce --all-containers --prefix

# Pod 내부에서 네트워크 진단
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  run netshoot --rm -it --image=nicolaka/netshoot -- /bin/bash
# Pod 내부에서:
#   ping product-service
#   dig product-service.ecommerce.svc.cluster.local
#   curl http://product-service:8002/health
#   tcpdump -i any host product-service

# 임시 Pod으로 PostgreSQL 접속
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce-data \
  run pg-client --rm -it --image=postgres:16-alpine -- \
  psql -h postgresql -U postgres -d order_db

# 리소스 YAML 출력 (디버깅용)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get deployment user-service -o yaml

# 라벨로 리소스 검색
kubectl --kubeconfig kubeconfig/dev.yaml get all -A -l app.kubernetes.io/part-of=ecommerce
```

### 6.3 운영 명령어

```bash
# 서비스 재시작 (롤링)
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce rollout restart deployment/user-service

# 강제 Pod 삭제
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce delete pod <pod-name> --grace-period=0 --force

# HPA 상태 확인
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce get hpa

# 수동 스케일
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce scale deployment/user-service --replicas=3

# ConfigMap 업데이트 후 Pod 재시작
kubectl --kubeconfig kubeconfig/dev.yaml -n ecommerce \
  rollout restart deployment/user-service

# 노드 드레인 (유지보수)
kubectl --kubeconfig kubeconfig/dev.yaml drain dev-worker1 --ignore-daemonsets --delete-emptydir-data
# 유지보수 완료 후
kubectl --kubeconfig kubeconfig/dev.yaml uncordon dev-worker1
```

### 6.4 Helm 디버깅

```bash
# Helm 릴리스 목록
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce list

# Helm 릴리스 상태
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce status user-service

# Helm 릴리스 히스토리
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce history user-service

# Helm 값 확인 (현재 적용된 values)
helm --kubeconfig kubeconfig/dev.yaml -n ecommerce get values user-service

# Helm 템플릿 렌더링 (dry-run)
helm --kubeconfig kubeconfig/dev.yaml template user-service ./helm/ecommerce-service \
  -f environments/dev/user-service-values.yaml \
  --set service.name=user-service

# Helm 차트 린트
helm lint ./helm/ecommerce-service -f environments/dev/user-service-values.yaml
```

### 6.5 빠른 진단 스크립트

```bash
#!/bin/bash
# 전체 시스템 빠른 진단
KUBECONFIG_DEV="kubeconfig/dev.yaml"

echo "=== 노드 상태 ==="
kubectl --kubeconfig $KUBECONFIG_DEV get nodes

echo ""
echo "=== 비정상 Pod ==="
kubectl --kubeconfig $KUBECONFIG_DEV get pods -A --field-selector=status.phase!=Running,status.phase!=Succeeded 2>/dev/null || echo "모두 정상"

echo ""
echo "=== 최근 Warning 이벤트 ==="
kubectl --kubeconfig $KUBECONFIG_DEV get events -A --field-selector type=Warning --sort-by='.lastTimestamp' | tail -10

echo ""
echo "=== 서비스 엔드포인트 ==="
kubectl --kubeconfig $KUBECONFIG_DEV -n ecommerce get endpoints

echo ""
echo "=== 리소스 사용량 (Top 5) ==="
kubectl --kubeconfig $KUBECONFIG_DEV top pods -n ecommerce --sort-by=cpu 2>/dev/null | head -6

echo ""
echo "=== HPA 상태 ==="
kubectl --kubeconfig $KUBECONFIG_DEV -n ecommerce get hpa 2>/dev/null || echo "HPA 없음"

echo ""
echo "=== 데이터 계층 ==="
kubectl --kubeconfig $KUBECONFIG_DEV -n ecommerce-data get pods
```
