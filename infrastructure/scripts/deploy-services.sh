#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# deploy-services.sh - Build and deploy all e-commerce microservices
#
# For each service:
#   1. Builds a Docker image (multi-arch for ARM64)
#   2. Pushes to Harbor registry
#   3. Deploys/upgrades via Helm
#
# Usage:
#   ./deploy-services.sh [--env dev|staging|prod] [--service <name>] [--skip-build]
#                        [--tag <tag>] [--dry-run]
# -----------------------------------------------------------------------------
set -euo pipefail

# ---- Configuration ----------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
SERVICES_DIR="${REPO_ROOT}/services"
HELM_DIR="${REPO_ROOT}/helm/ecommerce-service"
ENVS_DIR="${REPO_ROOT}/environments"

NAMESPACE="ecommerce"
ENVIRONMENT="${ENVIRONMENT:-dev}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
SKIP_BUILD=false
DRY_RUN=false
TARGET_SERVICE=""

# Harbor registry configuration
HARBOR_REGISTRY="${HARBOR_REGISTRY:-harbor.ecommerce.local}"
HARBOR_PROJECT="${HARBOR_PROJECT:-ecommerce}"

# All microservices
SERVICES=(
    "user-service"
    "product-service"
    "order-service"
    "payment-service"
    "delivery-service"
    "search-service"
    "review-service"
    "notification-service"
)

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# ---- Functions --------------------------------------------------------------

log_info()  { echo -e "${GREEN}[INFO]${NC}  $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*" >&2; }
log_step()  { echo -e "${BLUE}[STEP]${NC}  $*"; }

usage() {
    cat <<EOF
Usage: $(basename "$0") [OPTIONS]

Options:
  --env <env>          Environment: dev, staging, prod (default: dev)
  --service <name>     Deploy only a specific service (default: all)
  --tag <tag>          Docker image tag (default: latest)
  --skip-build         Skip Docker build, deploy existing images
  --dry-run            Print commands without executing
  -h, --help           Show this help message

Environment variables:
  HARBOR_REGISTRY      Harbor registry URL (default: harbor.ecommerce.local)
  HARBOR_PROJECT       Harbor project name (default: ecommerce)
  IMAGE_TAG            Docker image tag (default: latest)
EOF
    exit 0
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --env)        ENVIRONMENT="$2"; shift 2 ;;
            --service)    TARGET_SERVICE="$2"; shift 2 ;;
            --tag)        IMAGE_TAG="$2"; shift 2 ;;
            --skip-build) SKIP_BUILD=true; shift ;;
            --dry-run)    DRY_RUN=true; shift ;;
            -h|--help)    usage ;;
            *)            log_error "Unknown option: $1"; usage ;;
        esac
    done
}

run_cmd() {
    if [[ "${DRY_RUN}" == "true" ]]; then
        echo "[DRY-RUN] $*"
    else
        eval "$@"
    fi
}

# Build Docker image for a service
build_image() {
    local service="$1"
    local service_dir="${SERVICES_DIR}/${service}"
    local image="${HARBOR_REGISTRY}/${HARBOR_PROJECT}/${service}:${IMAGE_TAG}"

    if [[ ! -d "${service_dir}" ]]; then
        log_error "Service directory not found: ${service_dir}"
        return 1
    fi

    log_info "Building image: ${image}"

    # Check for Dockerfile
    local dockerfile="${service_dir}/Dockerfile"
    if [[ ! -f "${dockerfile}" ]]; then
        log_warn "No Dockerfile found for ${service}, skipping build"
        return 0
    fi

    # Build with Docker buildx for ARM64
    run_cmd docker buildx build \
        --platform linux/arm64 \
        --tag "${image}" \
        --file "${dockerfile}" \
        --build-arg "SERVICE_NAME=${service}" \
        --build-arg "BUILD_DATE=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        --build-arg "GIT_COMMIT=$(git -C "${REPO_ROOT}" rev-parse --short HEAD 2>/dev/null || echo 'unknown')" \
        --label "org.opencontainers.image.source=https://github.com/ecommerce/${service}" \
        --label "org.opencontainers.image.created=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
        --load \
        "${service_dir}"

    log_info "Image built: ${image}"
}

# Push Docker image to Harbor
push_image() {
    local service="$1"
    local image="${HARBOR_REGISTRY}/${HARBOR_PROJECT}/${service}:${IMAGE_TAG}"

    log_info "Pushing image: ${image}"
    run_cmd docker push "${image}"
    log_info "Image pushed: ${image}"
}

# Deploy a service via Helm
deploy_service() {
    local service="$1"
    local image="${HARBOR_REGISTRY}/${HARBOR_PROJECT}/${service}:${IMAGE_TAG}"

    log_info "Deploying ${service} (env: ${ENVIRONMENT}, tag: ${IMAGE_TAG})..."

    # Determine Helm chart and values
    local chart_dir="${HELM_DIR}"
    local service_helm_dir="${SERVICES_DIR}/${service}/helm"

    # Use per-service chart if it exists, otherwise use shared chart
    if [[ -d "${service_helm_dir}" && -f "${service_helm_dir}/Chart.yaml" ]]; then
        chart_dir="${service_helm_dir}"
    fi

    # Build values file arguments
    local values_args=""

    # Per-service values from service directory
    if [[ -f "${service_helm_dir}/values.yaml" ]]; then
        values_args="${values_args} -f ${service_helm_dir}/values.yaml"
    fi

    # Environment-specific values
    local env_values="${ENVS_DIR}/${ENVIRONMENT}/${service}-values.yaml"
    if [[ -f "${env_values}" ]]; then
        values_args="${values_args} -f ${env_values}"
    fi

    # Environment-level common values
    local env_common="${ENVS_DIR}/${ENVIRONMENT}/common-values.yaml"
    if [[ -f "${env_common}" ]]; then
        values_args="${values_args} -f ${env_common}"
    fi

    # Deploy with Helm
    run_cmd helm upgrade --install "${service}" "${chart_dir}" \
        --namespace "${NAMESPACE}" \
        --set image.repository="${HARBOR_REGISTRY}/${HARBOR_PROJECT}/${service}" \
        --set image.tag="${IMAGE_TAG}" \
        --set image.pullPolicy=Always \
        --set serviceAccount.name="${service}" \
        --set serviceAccount.create=false \
        --set nameOverride="${service}" \
        --set fullnameOverride="${service}" \
        --set nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set podLabels."app\\.kubernetes\\.io/name"="${service}" \
        --set podLabels."app\\.kubernetes\\.io/part-of"=ecommerce-platform \
        --set podLabels."app\\.kubernetes\\.io/version"="${IMAGE_TAG}" \
        --set podSecurityContext.runAsNonRoot=true \
        --set podSecurityContext.seccompProfile.type=RuntimeDefault \
        --set securityContext.allowPrivilegeEscalation=false \
        --set securityContext.capabilities.drop='{ALL}' \
        --set securityContext.readOnlyRootFilesystem=true \
        --set resources.requests.cpu=100m \
        --set resources.requests.memory=128Mi \
        --set resources.limits.cpu=500m \
        --set resources.limits.memory=512Mi \
        ${values_args} \
        --wait --timeout 180s

    log_info "${service} deployed successfully"
}

# Deploy all services or a specific one
deploy_all() {
    local services_to_deploy=("${SERVICES[@]}")

    # If a specific service was requested, deploy only that one
    if [[ -n "${TARGET_SERVICE}" ]]; then
        # Validate service name
        local found=false
        for svc in "${SERVICES[@]}"; do
            if [[ "${svc}" == "${TARGET_SERVICE}" ]]; then
                found=true
                break
            fi
        done
        if [[ "${found}" == "false" ]]; then
            log_error "Unknown service: ${TARGET_SERVICE}"
            log_info "Available services: ${SERVICES[*]}"
            exit 1
        fi
        services_to_deploy=("${TARGET_SERVICE}")
    fi

    local total=${#services_to_deploy[@]}
    local current=0
    local failed=()

    for service in "${services_to_deploy[@]}"; do
        ((current++))
        echo ""
        log_step "[${current}/${total}] Processing ${service}..."

        # Build and push
        if [[ "${SKIP_BUILD}" != "true" ]]; then
            if ! build_image "${service}"; then
                log_warn "Build failed for ${service}, skipping"
                failed+=("${service}")
                continue
            fi
            if ! push_image "${service}"; then
                log_warn "Push failed for ${service}, skipping"
                failed+=("${service}")
                continue
            fi
        fi

        # Deploy
        if ! deploy_service "${service}"; then
            log_warn "Deploy failed for ${service}"
            failed+=("${service}")
        fi
    done

    echo ""
    log_step "Deployment summary:"
    echo "  Total:    ${total}"
    echo "  Success:  $((total - ${#failed[@]}))"
    echo "  Failed:   ${#failed[@]}"

    if [[ ${#failed[@]} -gt 0 ]]; then
        log_error "Failed services: ${failed[*]}"
        return 1
    fi
}

# ---- Main -------------------------------------------------------------------

main() {
    parse_args "$@"

    log_step "Deploying e-commerce services (env: ${ENVIRONMENT}, tag: ${IMAGE_TAG})..."
    echo ""

    # Verify prerequisites
    if ! command -v helm &>/dev/null; then
        log_error "helm is required but not installed"
        exit 1
    fi

    if ! command -v kubectl &>/dev/null; then
        log_error "kubectl is required but not installed"
        exit 1
    fi

    if [[ "${SKIP_BUILD}" != "true" ]] && ! command -v docker &>/dev/null; then
        log_error "docker is required for building images (use --skip-build to skip)"
        exit 1
    fi

    # Verify namespace exists
    if ! kubectl get namespace "${NAMESPACE}" &>/dev/null; then
        log_error "Namespace '${NAMESPACE}' does not exist. Run setup-cluster.sh first."
        exit 1
    fi

    # Deploy services
    deploy_all

    echo ""
    log_step "All services deployed!"
    echo ""
    echo "Pods:"
    kubectl get pods -n "${NAMESPACE}" -o wide 2>/dev/null || true
    echo ""
    echo "Services:"
    kubectl get svc -n "${NAMESPACE}" 2>/dev/null || true
    echo ""
    echo "Ingress:"
    kubectl get ingress -n "${NAMESPACE}" 2>/dev/null || true
}

main "$@"
