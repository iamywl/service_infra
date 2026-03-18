#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# setup-data-layer.sh - Deploy data layer services for the e-commerce platform
#
# Deploys into the ecommerce-data namespace:
#   - PostgreSQL (Bitnami Helm chart)
#   - Redis (Bitnami Helm chart)
#   - RabbitMQ (Bitnami Helm chart)
#   - Elasticsearch (Elastic Helm chart)
#
# After deployment:
#   - Waits for all services to become ready
#   - Runs database initialization SQL
#   - Loads RabbitMQ definitions (exchanges, queues, bindings)
#   - Creates Elasticsearch index templates
#
# Usage:
#   ./setup-data-layer.sh [--env dev|staging|prod] [--skip-init] [--dry-run]
# -----------------------------------------------------------------------------
set -euo pipefail

# ---- Configuration ----------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DATA_DIR="${REPO_ROOT}/data"
ENVS_DIR="${REPO_ROOT}/environments"

NAMESPACE="ecommerce-data"
ENVIRONMENT="${ENVIRONMENT:-dev}"
SKIP_INIT=false
DRY_RUN=false

# Helm chart versions
POSTGRESQL_CHART_VERSION="${POSTGRESQL_CHART_VERSION:-16.3.2}"
REDIS_CHART_VERSION="${REDIS_CHART_VERSION:-20.4.0}"
RABBITMQ_CHART_VERSION="${RABBITMQ_CHART_VERSION:-15.0.5}"
ELASTICSEARCH_CHART_VERSION="${ELASTICSEARCH_CHART_VERSION:-8.5.1}"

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
  --env <env>        Environment: dev, staging, prod (default: dev)
  --skip-init        Skip database/queue initialization
  --dry-run          Print commands without executing
  -h, --help         Show this help message
EOF
    exit 0
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --env)       ENVIRONMENT="$2"; shift 2 ;;
            --skip-init) SKIP_INIT=true; shift ;;
            --dry-run)   DRY_RUN=true; shift ;;
            -h|--help)   usage ;;
            *)           log_error "Unknown option: $1"; usage ;;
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

# Load environment-specific values if they exist
get_values_file() {
    local service="$1"
    local values_file="${ENVS_DIR}/${ENVIRONMENT}/${service}-values.yaml"
    if [[ -f "${values_file}" ]]; then
        echo "-f ${values_file}"
    else
        echo ""
    fi
}

# Wait for a deployment/statefulset to be ready
wait_for_ready() {
    local resource_type="$1" resource_name="$2" timeout="${3:-300}"
    log_info "Waiting for ${resource_type}/${resource_name} to be ready (timeout: ${timeout}s)..."
    run_cmd kubectl wait --namespace "${NAMESPACE}" \
        --for=condition=Ready pod \
        --selector="app.kubernetes.io/name=${resource_name}" \
        --timeout="${timeout}s"
}

# ---- Helm Installations -----------------------------------------------------

add_helm_repos() {
    log_step "Adding Helm repositories..."
    run_cmd helm repo add bitnami https://charts.bitnami.com/bitnami 2>/dev/null || true
    run_cmd helm repo add elastic https://helm.elastic.co 2>/dev/null || true
    run_cmd helm repo update
}

install_postgresql() {
    log_step "Installing PostgreSQL..."

    local extra_values
    extra_values=$(get_values_file "postgresql")

    run_cmd helm upgrade --install postgresql bitnami/postgresql \
        --namespace "${NAMESPACE}" \
        --version "${POSTGRESQL_CHART_VERSION}" \
        --set image.tag=16 \
        --set architecture=standalone \
        --set auth.postgresPassword="\${POSTGRES_ADMIN_PASSWORD:-changeme}" \
        --set auth.database=ecommerce \
        --set primary.nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set primary.resources.requests.cpu=250m \
        --set primary.resources.requests.memory=256Mi \
        --set primary.resources.limits.cpu=1000m \
        --set primary.resources.limits.memory=1Gi \
        --set primary.persistence.size=20Gi \
        --set primary.persistence.storageClass=local-path \
        --set primary.podLabels."app\\.kubernetes\\.io/name"=postgresql \
        --set metrics.enabled=true \
        --set metrics.serviceMonitor.enabled=true \
        --set metrics.serviceMonitor.namespace=monitoring \
        --set primary.podSecurityContext.enabled=true \
        --set primary.podSecurityContext.runAsNonRoot=true \
        --set primary.podSecurityContext.seccompProfile.type=RuntimeDefault \
        --set primary.containerSecurityContext.enabled=true \
        --set primary.containerSecurityContext.allowPrivilegeEscalation=false \
        --set primary.containerSecurityContext.capabilities.drop='{ALL}' \
        ${extra_values} \
        --wait --timeout 300s

    log_info "PostgreSQL installed"
}

install_redis() {
    log_step "Installing Redis..."

    local extra_values
    extra_values=$(get_values_file "redis")

    run_cmd helm upgrade --install redis bitnami/redis \
        --namespace "${NAMESPACE}" \
        --version "${REDIS_CHART_VERSION}" \
        --set architecture=standalone \
        --set auth.enabled=true \
        --set auth.password="\${REDIS_PASSWORD:-changeme}" \
        --set master.nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set master.resources.requests.cpu=100m \
        --set master.resources.requests.memory=128Mi \
        --set master.resources.limits.cpu=500m \
        --set master.resources.limits.memory=512Mi \
        --set master.persistence.size=5Gi \
        --set master.persistence.storageClass=local-path \
        --set master.podLabels."app\\.kubernetes\\.io/name"=redis \
        --set metrics.enabled=true \
        --set metrics.serviceMonitor.enabled=true \
        --set metrics.serviceMonitor.namespace=monitoring \
        --set master.podSecurityContext.enabled=true \
        --set master.podSecurityContext.runAsNonRoot=true \
        --set master.podSecurityContext.seccompProfile.type=RuntimeDefault \
        --set master.containerSecurityContext.enabled=true \
        --set master.containerSecurityContext.allowPrivilegeEscalation=false \
        --set master.containerSecurityContext.capabilities.drop='{ALL}' \
        ${extra_values} \
        --wait --timeout 180s

    log_info "Redis installed"
}

install_rabbitmq() {
    log_step "Installing RabbitMQ..."

    local extra_values
    extra_values=$(get_values_file "rabbitmq")

    run_cmd helm upgrade --install rabbitmq bitnami/rabbitmq \
        --namespace "${NAMESPACE}" \
        --version "${RABBITMQ_CHART_VERSION}" \
        --set auth.username=ecommerce \
        --set auth.password="\${RABBITMQ_PASSWORD:-changeme}" \
        --set auth.erlangCookie="\${RABBITMQ_ERLANG_COOKIE:-secret-erlang-cookie}" \
        --set nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set resources.requests.cpu=250m \
        --set resources.requests.memory=256Mi \
        --set resources.limits.cpu=1000m \
        --set resources.limits.memory=1Gi \
        --set persistence.size=10Gi \
        --set persistence.storageClass=local-path \
        --set podLabels."app\\.kubernetes\\.io/name"=rabbitmq \
        --set metrics.enabled=true \
        --set metrics.serviceMonitor.enabled=true \
        --set metrics.serviceMonitor.namespace=monitoring \
        --set plugins="rabbitmq_management rabbitmq_prometheus rabbitmq_shovel rabbitmq_shovel_management" \
        --set podSecurityContext.enabled=true \
        --set podSecurityContext.runAsNonRoot=true \
        --set podSecurityContext.seccompProfile.type=RuntimeDefault \
        --set containerSecurityContext.enabled=true \
        --set containerSecurityContext.allowPrivilegeEscalation=false \
        --set containerSecurityContext.capabilities.drop='{ALL}' \
        ${extra_values} \
        --wait --timeout 300s

    log_info "RabbitMQ installed"
}

install_elasticsearch() {
    log_step "Installing Elasticsearch..."

    local extra_values
    extra_values=$(get_values_file "elasticsearch")

    run_cmd helm upgrade --install elasticsearch elastic/elasticsearch \
        --namespace "${NAMESPACE}" \
        --version "${ELASTICSEARCH_CHART_VERSION}" \
        --set replicas=1 \
        --set minimumMasterNodes=1 \
        --set nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set resources.requests.cpu=250m \
        --set resources.requests.memory=512Mi \
        --set resources.limits.cpu=1000m \
        --set resources.limits.memory=2Gi \
        --set volumeClaimTemplate.resources.requests.storage=20Gi \
        --set volumeClaimTemplate.storageClassName=local-path \
        --set labels."app\\.kubernetes\\.io/name"=elasticsearch \
        --set esJavaOpts="-Xmx1g -Xms1g" \
        --set antiAffinity=soft \
        --set secret.enabled=true \
        --set secret.password="\${ES_PASSWORD:-changeme}" \
        --set podSecurityContext.runAsNonRoot=true \
        --set podSecurityContext.runAsUser=1000 \
        --set podSecurityContext.fsGroup=1000 \
        --set podSecurityContext.seccompProfile.type=RuntimeDefault \
        --set securityContext.allowPrivilegeEscalation=false \
        --set securityContext.capabilities.drop='{ALL}' \
        ${extra_values} \
        --timeout 300s

    log_info "Elasticsearch installed"
}

# ---- Data Initialization ----------------------------------------------------

init_databases() {
    if [[ "${SKIP_INIT}" == "true" ]]; then
        log_info "Skipping database initialization (--skip-init)"
        return
    fi

    log_step "Running database initialization..."

    local init_sql="${DATA_DIR}/postgresql/init-databases.sql"
    if [[ ! -f "${init_sql}" ]]; then
        log_warn "Init SQL not found at ${init_sql}, creating default..."
        mkdir -p "${DATA_DIR}/postgresql"
        cat > "${init_sql}" <<'SQL'
-- E-commerce platform database initialization
-- Creates per-service databases with dedicated users

-- Service databases
CREATE DATABASE user_service_db;
CREATE DATABASE product_service_db;
CREATE DATABASE order_service_db;
CREATE DATABASE payment_service_db;
CREATE DATABASE delivery_service_db;
CREATE DATABASE review_service_db;
CREATE DATABASE notification_service_db;

-- Service users (passwords should be rotated via secrets management)
CREATE USER user_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER product_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER order_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER payment_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER delivery_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER review_svc WITH ENCRYPTED PASSWORD 'changeme';
CREATE USER notification_svc WITH ENCRYPTED PASSWORD 'changeme';

-- Grant permissions
GRANT ALL PRIVILEGES ON DATABASE user_service_db TO user_svc;
GRANT ALL PRIVILEGES ON DATABASE product_service_db TO product_svc;
GRANT ALL PRIVILEGES ON DATABASE order_service_db TO order_svc;
GRANT ALL PRIVILEGES ON DATABASE payment_service_db TO payment_svc;
GRANT ALL PRIVILEGES ON DATABASE delivery_service_db TO delivery_svc;
GRANT ALL PRIVILEGES ON DATABASE review_service_db TO review_svc;
GRANT ALL PRIVILEGES ON DATABASE notification_service_db TO notification_svc;
SQL
    fi

    # Get PostgreSQL pod name
    local pg_pod
    pg_pod=$(kubectl get pod -n "${NAMESPACE}" -l app.kubernetes.io/name=postgresql -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)

    if [[ -z "${pg_pod}" ]]; then
        log_error "PostgreSQL pod not found"
        return 1
    fi

    # Copy and run init SQL
    log_info "Running init SQL on ${pg_pod}..."
    run_cmd kubectl cp "${init_sql}" "${NAMESPACE}/${pg_pod}:/tmp/init-databases.sql"
    run_cmd kubectl exec -n "${NAMESPACE}" "${pg_pod}" -- \
        psql -U postgres -f /tmp/init-databases.sql

    log_info "Database initialization complete"
}

load_rabbitmq_definitions() {
    if [[ "${SKIP_INIT}" == "true" ]]; then
        log_info "Skipping RabbitMQ definitions (--skip-init)"
        return
    fi

    log_step "Loading RabbitMQ definitions..."

    local definitions_file="${DATA_DIR}/rabbitmq/definitions.json"
    if [[ ! -f "${definitions_file}" ]]; then
        log_warn "RabbitMQ definitions not found at ${definitions_file}, creating default..."
        mkdir -p "${DATA_DIR}/rabbitmq"
        cat > "${definitions_file}" <<'JSON'
{
  "exchanges": [
    {"name": "order.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "payment.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "product.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "delivery.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "notification.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "user.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "review.events", "vhost": "/", "type": "topic", "durable": true, "auto_delete": false},
    {"name": "dlx", "vhost": "/", "type": "direct", "durable": true, "auto_delete": false}
  ],
  "queues": [
    {"name": "order.created", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx", "x-dead-letter-routing-key": "order.created.dlq"}},
    {"name": "order.completed", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "order.cancelled", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "payment.processed", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "payment.failed", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "product.updated", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "product.stock.changed", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "delivery.status.updated", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "notification.email", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "notification.sms", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "notification.push", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}},
    {"name": "search.index.update", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {"x-dead-letter-exchange": "dlx"}}
  ],
  "bindings": [
    {"source": "order.events", "vhost": "/", "destination": "order.created", "destination_type": "queue", "routing_key": "order.created"},
    {"source": "order.events", "vhost": "/", "destination": "order.completed", "destination_type": "queue", "routing_key": "order.completed"},
    {"source": "order.events", "vhost": "/", "destination": "order.cancelled", "destination_type": "queue", "routing_key": "order.cancelled"},
    {"source": "payment.events", "vhost": "/", "destination": "payment.processed", "destination_type": "queue", "routing_key": "payment.processed"},
    {"source": "payment.events", "vhost": "/", "destination": "payment.failed", "destination_type": "queue", "routing_key": "payment.failed"},
    {"source": "product.events", "vhost": "/", "destination": "product.updated", "destination_type": "queue", "routing_key": "product.updated"},
    {"source": "product.events", "vhost": "/", "destination": "product.stock.changed", "destination_type": "queue", "routing_key": "product.stock.changed"},
    {"source": "product.events", "vhost": "/", "destination": "search.index.update", "destination_type": "queue", "routing_key": "product.#"},
    {"source": "delivery.events", "vhost": "/", "destination": "delivery.status.updated", "destination_type": "queue", "routing_key": "delivery.status.updated"},
    {"source": "order.events", "vhost": "/", "destination": "notification.email", "destination_type": "queue", "routing_key": "order.created"},
    {"source": "payment.events", "vhost": "/", "destination": "notification.email", "destination_type": "queue", "routing_key": "payment.processed"},
    {"source": "delivery.events", "vhost": "/", "destination": "notification.push", "destination_type": "queue", "routing_key": "delivery.status.updated"}
  ]
}
JSON
    fi

    # Get RabbitMQ pod name and credentials
    local rmq_pod
    rmq_pod=$(kubectl get pod -n "${NAMESPACE}" -l app.kubernetes.io/name=rabbitmq -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)

    if [[ -z "${rmq_pod}" ]]; then
        log_error "RabbitMQ pod not found"
        return 1
    fi

    # Load definitions via management API
    log_info "Loading RabbitMQ definitions on ${rmq_pod}..."
    run_cmd kubectl cp "${definitions_file}" "${NAMESPACE}/${rmq_pod}:/tmp/definitions.json"
    run_cmd kubectl exec -n "${NAMESPACE}" "${rmq_pod}" -- \
        rabbitmqadmin import /tmp/definitions.json \
        --username=ecommerce \
        --password="\${RABBITMQ_PASSWORD:-changeme}" 2>/dev/null || \
    run_cmd kubectl exec -n "${NAMESPACE}" "${rmq_pod}" -- \
        curl -s -u "ecommerce:\${RABBITMQ_PASSWORD:-changeme}" \
        -X POST -H "Content-Type: application/json" \
        -d @/tmp/definitions.json \
        http://localhost:15672/api/definitions

    log_info "RabbitMQ definitions loaded"
}

create_elasticsearch_templates() {
    if [[ "${SKIP_INIT}" == "true" ]]; then
        log_info "Skipping Elasticsearch templates (--skip-init)"
        return
    fi

    log_step "Creating Elasticsearch index templates..."

    local template_file="${DATA_DIR}/elasticsearch/index-template.json"
    if [[ ! -f "${template_file}" ]]; then
        log_warn "ES template not found at ${template_file}, creating default..."
        mkdir -p "${DATA_DIR}/elasticsearch"
        cat > "${template_file}" <<'JSON'
{
  "index_patterns": ["products-*"],
  "template": {
    "settings": {
      "number_of_shards": 1,
      "number_of_replicas": 0,
      "analysis": {
        "analyzer": {
          "product_analyzer": {
            "type": "custom",
            "tokenizer": "standard",
            "filter": ["lowercase", "stop", "snowball"]
          },
          "autocomplete_analyzer": {
            "type": "custom",
            "tokenizer": "standard",
            "filter": ["lowercase", "edge_ngram_filter"]
          }
        },
        "filter": {
          "edge_ngram_filter": {
            "type": "edge_ngram",
            "min_gram": 2,
            "max_gram": 20
          }
        }
      }
    },
    "mappings": {
      "properties": {
        "id": {"type": "keyword"},
        "name": {
          "type": "text",
          "analyzer": "product_analyzer",
          "fields": {
            "autocomplete": {"type": "text", "analyzer": "autocomplete_analyzer"},
            "keyword": {"type": "keyword"}
          }
        },
        "description": {"type": "text", "analyzer": "product_analyzer"},
        "category": {"type": "keyword"},
        "brand": {"type": "keyword"},
        "price": {"type": "scaled_float", "scaling_factor": 100},
        "currency": {"type": "keyword"},
        "stock": {"type": "integer"},
        "rating": {"type": "float"},
        "review_count": {"type": "integer"},
        "tags": {"type": "keyword"},
        "attributes": {"type": "object", "enabled": true},
        "images": {"type": "keyword"},
        "created_at": {"type": "date"},
        "updated_at": {"type": "date"},
        "is_active": {"type": "boolean"}
      }
    }
  },
  "priority": 100
}
JSON
    fi

    # Port-forward to Elasticsearch and create template
    local es_pod
    es_pod=$(kubectl get pod -n "${NAMESPACE}" -l app.kubernetes.io/name=elasticsearch -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)

    if [[ -z "${es_pod}" ]]; then
        log_error "Elasticsearch pod not found"
        return 1
    fi

    log_info "Creating index template on ${es_pod}..."
    run_cmd kubectl cp "${template_file}" "${NAMESPACE}/${es_pod}:/tmp/index-template.json"
    run_cmd kubectl exec -n "${NAMESPACE}" "${es_pod}" -- \
        curl -s -X PUT "http://localhost:9200/_index_template/products-template" \
        -H "Content-Type: application/json" \
        -d @/tmp/index-template.json

    # Create initial index
    run_cmd kubectl exec -n "${NAMESPACE}" "${es_pod}" -- \
        curl -s -X PUT "http://localhost:9200/products-v1" \
        -H "Content-Type: application/json"

    # Create alias
    run_cmd kubectl exec -n "${NAMESPACE}" "${es_pod}" -- \
        curl -s -X POST "http://localhost:9200/_aliases" \
        -H "Content-Type: application/json" \
        -d '{"actions":[{"add":{"index":"products-v1","alias":"products"}}]}'

    log_info "Elasticsearch index templates created"
}

# ---- Main -------------------------------------------------------------------

main() {
    parse_args "$@"

    log_step "Deploying data layer (environment: ${ENVIRONMENT})..."
    echo ""

    # Ensure namespace exists
    run_cmd kubectl get namespace "${NAMESPACE}" >/dev/null 2>&1 || \
        run_cmd kubectl create namespace "${NAMESPACE}"

    # Add Helm repos
    add_helm_repos

    # Install data services
    install_postgresql
    install_redis
    install_rabbitmq
    install_elasticsearch

    # Wait for all pods
    log_step "Waiting for all data layer pods to be ready..."
    run_cmd kubectl wait --namespace "${NAMESPACE}" \
        --for=condition=Ready pod --all \
        --timeout=600s || log_warn "Some pods may not be ready"

    # Initialize data
    init_databases
    load_rabbitmq_definitions
    create_elasticsearch_templates

    log_step "Data layer deployment complete!"
    echo ""
    echo "Pods in ${NAMESPACE}:"
    kubectl get pods -n "${NAMESPACE}" -o wide 2>/dev/null || true
    echo ""
    echo "Services in ${NAMESPACE}:"
    kubectl get svc -n "${NAMESPACE}" 2>/dev/null || true
}

main "$@"
