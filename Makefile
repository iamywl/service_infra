# ============================================
# 이커머스 플랫폼 빌드 & 배포 자동화
# ============================================

REGISTRY ?= harbor.ecommerce.local:30443/ecommerce
TAG ?= $(shell git rev-parse --short HEAD)
ENV ?= dev
KUBECONFIG_DIR ?= ../tart-infra/kubeconfig

SERVICES = user-service product-service order-service payment-service \
           delivery-service search-service review-service notification-service

# 환경별 kubeconfig
KUBECONFIG_FILE = $(KUBECONFIG_DIR)/$(ENV).yaml

.PHONY: help
help: ## 도움말 표시
	@echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
	@echo "  이커머스 플랫폼 빌드 & 배포"
	@echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
	@echo ""
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
	@echo ""
	@echo "  ENV=$(ENV)  REGISTRY=$(REGISTRY)  TAG=$(TAG)"

# ============================================
# 빌드
# ============================================

.PHONY: build
build: $(addprefix build-,$(SERVICES)) ## 모든 서비스 Docker 이미지 빌드

.PHONY: build-%
build-%: ## 특정 서비스 빌드 (예: make build-user-service)
	@echo "🔨 Building $*..."
	docker buildx build --load -t $(REGISTRY)/$*:$(TAG) -t $(REGISTRY)/$*:latest \
		-f services/$*/Dockerfile services/$*/
	@echo "✅ $* built successfully"

.PHONY: push
push: $(addprefix push-,$(SERVICES)) ## 모든 이미지를 Harbor에 푸시

.PHONY: push-%
push-%: ## 특정 서비스 이미지 푸시
	docker push $(REGISTRY)/$*:$(TAG)
	docker push $(REGISTRY)/$*:latest

# ============================================
# 린트 & 테스트
# ============================================

.PHONY: lint
lint: $(addprefix lint-,$(SERVICES)) ## 모든 서비스 코드 린트

.PHONY: lint-%
lint-%:
	cd services/$* && python -m ruff check src/ || true
	cd services/$* && python -m mypy src/ --ignore-missing-imports || true

.PHONY: test
test: $(addprefix test-,$(SERVICES)) ## 모든 서비스 테스트 실행

.PHONY: test-%
test-%:
	cd services/$* && python -m pytest tests/ -v || true

.PHONY: helm-lint
helm-lint: $(addprefix helm-lint-,$(SERVICES)) ## 모든 Helm chart 린트

.PHONY: helm-lint-%
helm-lint-%:
	helm lint services/$*/helm/

# ============================================
# 배포
# ============================================

.PHONY: deploy
deploy: deploy-data deploy-services ## 전체 배포 (데이터 + 서비스)

.PHONY: deploy-data
deploy-data: ## 데이터 레이어 배포 (PostgreSQL, Redis, RabbitMQ, ES)
	KUBECONFIG=$(KUBECONFIG_FILE) bash infrastructure/scripts/setup-data-layer.sh $(ENV)

.PHONY: deploy-services
deploy-services: $(addprefix deploy-svc-,$(SERVICES)) ## 모든 서비스 배포

.PHONY: deploy-svc-%
deploy-svc-%: ## 특정 서비스 배포 (예: make deploy-svc-user-service ENV=dev)
	KUBECONFIG=$(KUBECONFIG_FILE) helm upgrade --install $* \
		services/$*/helm/ \
		-n ecommerce \
		--set image.repository=$(REGISTRY)/$* \
		--set image.tag=$(TAG) \
		-f services/$*/helm/values.yaml \
		-f services/$*/helm/values-$(ENV).yaml \
		--create-namespace \
		--wait --timeout 300s

.PHONY: deploy-gateway
deploy-gateway: ## API Gateway (Kong) 배포
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f services/api-gateway/kong-config.yaml -n ecommerce
	KUBECONFIG=$(KUBECONFIG_FILE) helm upgrade --install kong kong/kong \
		-n ecommerce -f services/api-gateway/kong.yaml --wait

# ============================================
# 인프라
# ============================================

.PHONY: setup-cluster
setup-cluster: ## K8s 클러스터 부트스트랩
	bash infrastructure/scripts/setup-cluster.sh $(ENV)

.PHONY: setup-namespaces
setup-namespaces: ## 네임스페이스 + RBAC + 네트워크 정책 적용
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/namespaces.yaml
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/rbac/
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/network-policies/
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/pod-security/

.PHONY: setup-ingress
setup-ingress: ## Ingress Controller + MetalLB 설치
	KUBECONFIG=$(KUBECONFIG_FILE) helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
		-n ingress --create-namespace -f infrastructure/k8s/ingress/nginx-ingress-values.yaml
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/ingress/metallb-config.yaml
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl apply -f infrastructure/k8s/ingress/ingress-routes.yaml

# ============================================
# 플랫폼 (Platform 클러스터에만 배포)
# ============================================

.PHONY: setup-platform
setup-platform: setup-harbor setup-argocd setup-monitoring setup-logging setup-tracing ## 전체 플랫폼 설정

.PHONY: setup-harbor
setup-harbor: ## Harbor 설치
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install harbor harbor/harbor \
		-n harbor --create-namespace -f platform/harbor/values.yaml --wait --timeout 600s

.PHONY: setup-argocd
setup-argocd: ## ArgoCD 설치
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install argocd argo/argo-cd \
		-n argocd --create-namespace -f platform/argocd/values.yaml --wait
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml kubectl apply -f platform/argocd/applicationset.yaml

.PHONY: setup-monitoring
setup-monitoring: ## Prometheus + Grafana 설치
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install monitoring \
		prometheus-community/kube-prometheus-stack \
		-n monitoring --create-namespace -f platform/monitoring/prometheus/values.yaml --wait

.PHONY: setup-logging
setup-logging: ## Loki + Promtail 설치
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install loki grafana/loki \
		-n logging --create-namespace -f platform/logging/loki/values.yaml --wait
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install promtail grafana/promtail \
		-n logging -f platform/logging/promtail/values.yaml --wait

.PHONY: setup-tracing
setup-tracing: ## Jaeger 설치
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml helm upgrade --install jaeger jaegertracing/jaeger \
		-n tracing --create-namespace -f platform/tracing/jaeger/values.yaml --wait

# ============================================
# 운영
# ============================================

.PHONY: status
status: ## 클러스터 상태 확인
	@echo "━━━ $(ENV) 클러스터 상태 ━━━"
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl get nodes -o wide
	@echo ""
	@echo "━━━ 서비스 Pod 상태 ━━━"
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl get pods -n ecommerce -o wide
	@echo ""
	@echo "━━━ 데이터 레이어 상태 ━━━"
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl get pods -n ecommerce-data -o wide

.PHONY: logs
logs: ## 특정 서비스 로그 (예: make logs SVC=order-service)
	KUBECONFIG=$(KUBECONFIG_FILE) kubectl logs -n ecommerce -l app.kubernetes.io/name=$(SVC) -f --tail=100

.PHONY: port-forward
port-forward: ## Grafana 포트 포워딩 (localhost:3000)
	KUBECONFIG=$(KUBECONFIG_DIR)/platform.yaml kubectl port-forward -n monitoring svc/monitoring-grafana 3000:80

.PHONY: rollback
rollback: ## 특정 서비스 롤백 (예: make rollback SVC=order-service)
	KUBECONFIG=$(KUBECONFIG_FILE) helm rollback $(SVC) -n ecommerce

# ============================================
# 정리
# ============================================

.PHONY: clean
clean: ## 빌드된 이미지 정리
	@for svc in $(SERVICES); do \
		docker rmi $(REGISTRY)/$$svc:$(TAG) 2>/dev/null || true; \
	done

.PHONY: destroy
destroy: ## 전체 서비스 삭제 (주의!)
	@echo "⚠️  $(ENV) 환경의 모든 서비스를 삭제합니다."
	@read -p "계속하시겠습니까? (y/N): " confirm && [ "$$confirm" = "y" ] || exit 1
	@for svc in $(SERVICES); do \
		KUBECONFIG=$(KUBECONFIG_FILE) helm uninstall $$svc -n ecommerce 2>/dev/null || true; \
	done
