#!/usr/bin/env bash
# -----------------------------------------------------------------------------
# setup-cluster.sh - Bootstrap a kubeadm cluster on Tart VMs (ARM64)
#
# This script:
#   1. Reads cluster configuration from tart-infra
#   2. Initializes the control plane with kubeadm
#   3. Joins worker nodes
#   4. Installs Cilium CNI
#   5. Installs MetalLB and NGINX Ingress Controller
#   6. Creates namespaces and applies RBAC policies
#
# Prerequisites:
#   - Tart VMs are running and accessible via SSH
#   - kubeadm, kubelet, kubectl installed on all nodes
#   - containerd configured on all nodes
#   - SSH key-based auth configured for all nodes
#
# Usage:
#   ./setup-cluster.sh [--config <path>] [--skip-init] [--skip-cni] [--dry-run]
# -----------------------------------------------------------------------------
set -euo pipefail

# ---- Configuration ----------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
INFRA_DIR="${REPO_ROOT}/infrastructure"
K8S_DIR="${INFRA_DIR}/k8s"
TART_DIR="${INFRA_DIR}/tart"

# Cluster defaults (override via config file or environment variables)
CLUSTER_NAME="${CLUSTER_NAME:-ecommerce-cluster}"
POD_CIDR="${POD_CIDR:-10.244.0.0/16}"
SERVICE_CIDR="${SERVICE_CIDR:-10.96.0.0/12}"
K8S_VERSION="${K8S_VERSION:-1.30}"
CILIUM_VERSION="${CILIUM_VERSION:-1.16.4}"
METALLB_VERSION="${METALLB_VERSION:-0.14.9}"
NGINX_INGRESS_VERSION="${NGINX_INGRESS_VERSION:-4.11.3}"

# Tart VM SSH settings
SSH_USER="${SSH_USER:-admin}"
SSH_KEY="${SSH_KEY:-${HOME}/.ssh/tart_rsa}"
SSH_OPTS="-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=10"

# Flags
SKIP_INIT=false
SKIP_CNI=false
DRY_RUN=false
CONFIG_FILE=""

# Colors for output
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
  --config <path>    Path to cluster config file (default: tart-infra/cluster.yaml)
  --skip-init        Skip kubeadm init (useful for re-running post-init steps)
  --skip-cni         Skip Cilium CNI installation
  --dry-run          Print commands without executing
  -h, --help         Show this help message

Environment variables:
  CLUSTER_NAME       Cluster name (default: ecommerce-cluster)
  POD_CIDR           Pod network CIDR (default: 10.244.0.0/16)
  SERVICE_CIDR       Service CIDR (default: 10.96.0.0/12)
  K8S_VERSION        Kubernetes version (default: 1.30)
  SSH_USER           SSH user for Tart VMs (default: admin)
  SSH_KEY            SSH private key path (default: ~/.ssh/tart_rsa)
EOF
    exit 0
}

parse_args() {
    while [[ $# -gt 0 ]]; do
        case "$1" in
            --config)    CONFIG_FILE="$2"; shift 2 ;;
            --skip-init) SKIP_INIT=true; shift ;;
            --skip-cni)  SKIP_CNI=true; shift ;;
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

ssh_cmd() {
    local host="$1"; shift
    run_cmd ssh ${SSH_OPTS} -i "${SSH_KEY}" "${SSH_USER}@${host}" "$@"
}

scp_file() {
    local src="$1" host="$2" dest="$3"
    run_cmd scp ${SSH_OPTS} -i "${SSH_KEY}" "${src}" "${SSH_USER}@${host}:${dest}"
}

# Parse cluster configuration from tart-infra
# Expected format: YAML with master_ip, worker_ips list
parse_cluster_config() {
    log_step "Parsing cluster configuration..."

    if [[ -n "${CONFIG_FILE}" && -f "${CONFIG_FILE}" ]]; then
        log_info "Using config file: ${CONFIG_FILE}"
    elif [[ -f "${TART_DIR}/cluster.yaml" ]]; then
        CONFIG_FILE="${TART_DIR}/cluster.yaml"
        log_info "Using default config: ${CONFIG_FILE}"
    else
        log_error "No cluster config found. Create ${TART_DIR}/cluster.yaml or use --config"
        log_info "Expected format:"
        cat <<'EXAMPLE'
cluster:
  name: ecommerce-cluster
  master:
    ip: 192.168.64.2
    hostname: k8s-master
  workers:
    - ip: 192.168.64.3
      hostname: k8s-worker-1
    - ip: 192.168.64.4
      hostname: k8s-worker-2
    - ip: 192.168.64.5
      hostname: k8s-worker-3
EXAMPLE
        exit 1
    fi

    # Parse YAML config (requires yq or fallback to grep-based parsing)
    if command -v yq &>/dev/null; then
        MASTER_IP=$(yq '.cluster.master.ip' "${CONFIG_FILE}")
        MASTER_HOSTNAME=$(yq '.cluster.master.hostname' "${CONFIG_FILE}")
        WORKER_IPS=($(yq '.cluster.workers[].ip' "${CONFIG_FILE}"))
        WORKER_HOSTNAMES=($(yq '.cluster.workers[].hostname' "${CONFIG_FILE}"))
    else
        log_warn "yq not found, falling back to environment variables"
        MASTER_IP="${MASTER_IP:?Set MASTER_IP or install yq}"
        MASTER_HOSTNAME="${MASTER_HOSTNAME:-k8s-master}"
        # Comma-separated worker IPs
        IFS=',' read -ra WORKER_IPS <<< "${WORKER_IPS:?Set WORKER_IPS or install yq}"
        IFS=',' read -ra WORKER_HOSTNAMES <<< "${WORKER_HOSTNAMES:-}"
    fi

    log_info "Master: ${MASTER_HOSTNAME} (${MASTER_IP})"
    for i in "${!WORKER_IPS[@]}"; do
        log_info "Worker ${i}: ${WORKER_HOSTNAMES[$i]:-worker-$i} (${WORKER_IPS[$i]})"
    done
}

# Verify prerequisites on all nodes
verify_prerequisites() {
    log_step "Verifying prerequisites on all nodes..."

    local all_nodes=("${MASTER_IP}" "${WORKER_IPS[@]}")
    for node in "${all_nodes[@]}"; do
        log_info "Checking node: ${node}"
        ssh_cmd "${node}" "
            command -v kubeadm >/dev/null 2>&1 || { echo 'kubeadm not found'; exit 1; }
            command -v kubelet >/dev/null 2>&1 || { echo 'kubelet not found'; exit 1; }
            command -v containerd >/dev/null 2>&1 || { echo 'containerd not found'; exit 1; }
            # Verify ARM64 architecture
            arch=\$(uname -m)
            if [[ \"\${arch}\" != 'aarch64' && \"\${arch}\" != 'arm64' ]]; then
                echo \"WARNING: Expected ARM64, got \${arch}\"
            fi
            echo 'Prerequisites OK'
        "
    done
}

# Initialize kubeadm on master node
init_master() {
    if [[ "${SKIP_INIT}" == "true" ]]; then
        log_info "Skipping kubeadm init (--skip-init)"
        return
    fi

    log_step "Initializing kubeadm on master node (${MASTER_IP})..."

    # Generate kubeadm config
    local kubeadm_config="/tmp/kubeadm-config.yaml"
    cat > "${kubeadm_config}" <<EOF
apiVersion: kubeadm.k8s.io/v1beta3
kind: InitConfiguration
nodeRegistration:
  criSocket: unix:///var/run/containerd/containerd.sock
  kubeletExtraArgs:
    node-ip: ${MASTER_IP}
---
apiVersion: kubeadm.k8s.io/v1beta3
kind: ClusterConfiguration
clusterName: ${CLUSTER_NAME}
kubernetesVersion: v${K8S_VERSION}.0
controlPlaneEndpoint: ${MASTER_IP}:6443
networking:
  podSubnet: ${POD_CIDR}
  serviceSubnet: ${SERVICE_CIDR}
  dnsDomain: cluster.local
apiServer:
  extraArgs:
    enable-admission-plugins: NodeRestriction,PodSecurity
---
apiVersion: kubelet.config.k8s.io/v1beta1
kind: KubeletConfiguration
cgroupDriver: systemd
EOF

    # Copy config and run kubeadm init
    scp_file "${kubeadm_config}" "${MASTER_IP}" "/tmp/kubeadm-config.yaml"
    ssh_cmd "${MASTER_IP}" "
        sudo kubeadm init --config /tmp/kubeadm-config.yaml --upload-certs --skip-phases=addon/kube-proxy 2>&1 | tee /tmp/kubeadm-init.log
        # Set up kubectl for admin user
        mkdir -p \${HOME}/.kube
        sudo cp /etc/kubernetes/admin.conf \${HOME}/.kube/config
        sudo chown \$(id -u):\$(id -g) \${HOME}/.kube/config
    "

    # Retrieve kubeconfig
    log_info "Retrieving kubeconfig from master..."
    mkdir -p "${HOME}/.kube"
    run_cmd scp ${SSH_OPTS} -i "${SSH_KEY}" \
        "${SSH_USER}@${MASTER_IP}:/etc/kubernetes/admin.conf" \
        "${HOME}/.kube/${CLUSTER_NAME}.conf" 2>/dev/null || \
    ssh_cmd "${MASTER_IP}" "cat \${HOME}/.kube/config" > "${HOME}/.kube/${CLUSTER_NAME}.conf"

    export KUBECONFIG="${HOME}/.kube/${CLUSTER_NAME}.conf"
    log_info "KUBECONFIG set to ${KUBECONFIG}"

    # Extract join command
    JOIN_CMD=$(ssh_cmd "${MASTER_IP}" "kubeadm token create --print-join-command 2>/dev/null")
    log_info "Join command retrieved"
}

# Join worker nodes to the cluster
join_workers() {
    if [[ "${SKIP_INIT}" == "true" ]]; then
        log_info "Skipping worker join (--skip-init)"
        return
    fi

    log_step "Joining worker nodes to the cluster..."

    if [[ -z "${JOIN_CMD:-}" ]]; then
        JOIN_CMD=$(ssh_cmd "${MASTER_IP}" "kubeadm token create --print-join-command 2>/dev/null")
    fi

    for i in "${!WORKER_IPS[@]}"; do
        local worker_ip="${WORKER_IPS[$i]}"
        local worker_name="${WORKER_HOSTNAMES[$i]:-worker-$i}"
        log_info "Joining worker: ${worker_name} (${worker_ip})"
        ssh_cmd "${worker_ip}" "sudo ${JOIN_CMD}"
    done

    # Wait for nodes to be ready
    log_info "Waiting for all nodes to become Ready..."
    local retries=30
    while [[ ${retries} -gt 0 ]]; do
        local not_ready
        not_ready=$(kubectl get nodes --no-headers 2>/dev/null | grep -cv "Ready" || true)
        if [[ "${not_ready}" -eq 0 ]]; then
            log_info "All nodes are Ready"
            kubectl get nodes -o wide
            return
        fi
        log_info "Waiting for nodes... (${retries} retries left)"
        sleep 10
        ((retries--))
    done
    log_warn "Some nodes may not be ready yet. Check with: kubectl get nodes"
}

# Install Cilium CNI
install_cilium() {
    if [[ "${SKIP_CNI}" == "true" ]]; then
        log_info "Skipping Cilium installation (--skip-cni)"
        return
    fi

    log_step "Installing Cilium CNI v${CILIUM_VERSION}..."

    # Install Cilium CLI if not present
    if ! command -v cilium &>/dev/null; then
        log_info "Installing Cilium CLI..."
        run_cmd curl -L --silent --fail \
            "https://github.com/cilium/cilium-cli/releases/latest/download/cilium-darwin-arm64.tar.gz" | \
            tar xz -C /usr/local/bin
    fi

    # Install Cilium with kube-proxy replacement (kubeadm skipped kube-proxy phase)
    run_cmd cilium install \
        --version "${CILIUM_VERSION}" \
        --set kubeProxyReplacement=true \
        --set k8sServiceHost="${MASTER_IP}" \
        --set k8sServicePort=6443 \
        --set hubble.enabled=true \
        --set hubble.relay.enabled=true \
        --set hubble.ui.enabled=true \
        --set ipam.mode=kubernetes \
        --set nodePort.enabled=true \
        --set hostServices.enabled=true \
        --set externalIPs.enabled=true

    # Wait for Cilium to be ready
    log_info "Waiting for Cilium to become ready..."
    run_cmd cilium status --wait

    log_info "Cilium CNI installed successfully"
}

# Install MetalLB
install_metallb() {
    log_step "Installing MetalLB v${METALLB_VERSION}..."

    # Add Helm repo
    run_cmd helm repo add metallb https://metallb.github.io/metallb 2>/dev/null || true
    run_cmd helm repo update

    # Install MetalLB
    run_cmd helm upgrade --install metallb metallb/metallb \
        --namespace metallb-system \
        --create-namespace \
        --version "${METALLB_VERSION}" \
        --set speaker.nodeSelector."kubernetes\\.io/arch"=arm64 \
        --set controller.nodeSelector."kubernetes\\.io/arch"=arm64 \
        --wait --timeout 120s

    # Wait for MetalLB pods
    log_info "Waiting for MetalLB pods..."
    run_cmd kubectl wait --namespace metallb-system \
        --for=condition=Ready pod \
        --selector=app.kubernetes.io/name=metallb \
        --timeout=120s

    # Apply IP address pool and L2 advertisement configuration
    log_info "Applying MetalLB IP pool configuration..."
    run_cmd kubectl apply -f "${K8S_DIR}/ingress/metallb-config.yaml"

    log_info "MetalLB installed successfully"
}

# Install NGINX Ingress Controller
install_nginx_ingress() {
    log_step "Installing NGINX Ingress Controller v${NGINX_INGRESS_VERSION}..."

    # Add Helm repo
    run_cmd helm repo add ingress-nginx https://kubernetes.github.io/ingress-nginx 2>/dev/null || true
    run_cmd helm repo update

    # Install with custom values for ARM64
    run_cmd helm upgrade --install ingress-nginx ingress-nginx/ingress-nginx \
        --namespace ingress-nginx \
        --create-namespace \
        --version "${NGINX_INGRESS_VERSION}" \
        -f "${K8S_DIR}/ingress/nginx-ingress-values.yaml" \
        --wait --timeout 180s

    # Verify ingress controller
    log_info "Waiting for NGINX Ingress Controller..."
    run_cmd kubectl wait --namespace ingress-nginx \
        --for=condition=Ready pod \
        --selector=app.kubernetes.io/component=controller \
        --timeout=120s

    log_info "NGINX Ingress Controller installed successfully"
}

# Create namespaces and apply RBAC
setup_namespaces_and_rbac() {
    log_step "Creating namespaces and applying RBAC..."

    # Apply namespaces (includes Pod Security Standards labels)
    run_cmd kubectl apply -f "${K8S_DIR}/namespaces.yaml"

    # Apply RBAC
    run_cmd kubectl apply -f "${K8S_DIR}/rbac/service-accounts.yaml"
    run_cmd kubectl apply -f "${K8S_DIR}/rbac/roles.yaml"
    run_cmd kubectl apply -f "${K8S_DIR}/rbac/role-bindings.yaml"

    # Apply network policies
    run_cmd kubectl apply -f "${K8S_DIR}/network-policies/default-deny.yaml"
    run_cmd kubectl apply -f "${K8S_DIR}/network-policies/service-policies.yaml"
    run_cmd kubectl apply -f "${K8S_DIR}/network-policies/data-policies.yaml"
    run_cmd kubectl apply -f "${K8S_DIR}/network-policies/monitoring-policies.yaml"

    # Apply ingress routes
    run_cmd kubectl apply -f "${K8S_DIR}/ingress/ingress-routes.yaml"

    log_info "Namespaces, RBAC, and network policies applied"
}

# Print cluster summary
print_summary() {
    log_step "Cluster setup complete!"
    echo ""
    echo "============================================="
    echo " Cluster: ${CLUSTER_NAME}"
    echo " Master:  ${MASTER_IP}"
    echo " Workers: ${WORKER_IPS[*]}"
    echo "============================================="
    echo ""
    echo "Kubeconfig: ${HOME}/.kube/${CLUSTER_NAME}.conf"
    echo ""
    echo "Quick checks:"
    echo "  kubectl get nodes -o wide"
    echo "  cilium status"
    echo "  kubectl get pods -n metallb-system"
    echo "  kubectl get pods -n ingress-nginx"
    echo "  kubectl get ns"
    echo ""
    echo "Next steps:"
    echo "  1. Deploy data layer:  ./setup-data-layer.sh"
    echo "  2. Deploy services:    ./deploy-services.sh"
    echo ""
}

# ---- Main -------------------------------------------------------------------

main() {
    parse_args "$@"

    log_step "Starting cluster setup for ${CLUSTER_NAME}..."
    echo ""

    parse_cluster_config
    verify_prerequisites
    init_master
    join_workers
    install_cilium
    install_metallb
    install_nginx_ingress
    setup_namespaces_and_rbac
    print_summary
}

main "$@"
