#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=lib/common.sh
source "$SCRIPT_DIR/lib/common.sh"

APP_DIR="${APP_DIR:-$PROJECT_ROOT}"
MIN_DISK_GB="${MIN_DISK_GB:-10}"
MIN_RAM_MB="${MIN_RAM_MB:-1800}"

check_root_or_sudo() {
  if [[ "$EUID" -ne 0 ]]; then
    die "Please run with sudo: sudo $0"
  fi
}

check_ubuntu() {
  [[ -f /etc/os-release ]] || die "/etc/os-release not found."
  # shellcheck disable=SC1091
  source /etc/os-release
  [[ "${ID:-}" == "ubuntu" ]] || die "Unsupported OS '${ID:-unknown}'. Ubuntu 22.04+ is required."
  log_info "OS verified: ${PRETTY_NAME:-Ubuntu}"
}

check_resources() {
  local cpus ram_mb avail_gb
  cpus="$(nproc)"
  ram_mb="$(awk '/MemTotal/ {printf "%d", $2/1024}' /proc/meminfo)"
  avail_gb="$(df -BG --output=avail "$APP_DIR" | tail -n1 | tr -dc '0-9')"
  log_info "Resources: CPU=${cpus} cores, RAM=${ram_mb} MB, Free disk=${avail_gb} GB"
  if [[ "$ram_mb" -lt "$MIN_RAM_MB" ]]; then
    log_warn "RAM (${ram_mb} MB) is below recommended 2048 MB; consider adding swap."
  fi
  if [[ "$avail_gb" -lt "$MIN_DISK_GB" ]]; then
    die "Insufficient free disk (${avail_gb} GB < ${MIN_DISK_GB} GB minimum)."
  fi
}

check_network_and_ports() {
  if ! curl -fsSL --max-time 8 https://download.docker.com/ >/dev/null 2>&1; then
    die "Outbound HTTPS check to download.docker.com failed. Verify internet/DNS."
  fi
  for port in 80 443; do
    if ss -tuln | awk '{print $5}' | grep -qE "[:.]${port}$"; then
      log_warn "Port $port is already in use; stop conflicting service before Caddy deployment."
    fi
  done
  if ! ss -tuln | awk '{print $5}' | grep -qE '[:.]22$'; then
    log_warn "SSH port 22 listener not detected via ss; verify SSH configuration before enabling UFW."
  else
    log_info "SSH listener on port 22 verified."
  fi
}

install_docker_official() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    log_info "Docker Engine and Compose plugin already installed: $(docker --version)"
    systemctl enable --now docker
    return 0
  fi

  log_info "Installing Docker Engine and Docker Compose plugin from official Docker apt repo..."
  apt-get update -y
  apt-get install -y ca-certificates curl gnupg lsb-release ufw openssl python3 git openssh-client
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc

  local arch codename
  arch="$(dpkg --print-architecture)"
  # shellcheck disable=SC1091
  codename="$(. /etc/os-release && echo "$VERSION_CODENAME")"
  echo "deb [arch=${arch} signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${codename} stable" \
    > /etc/apt/sources.list.d/docker.list

  apt-get update -y
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
}

configure_firewall_safely() {
  if ! command -v ufw >/dev/null 2>&1; then
    apt-get install -y ufw
  fi
  log_info "Configuring UFW safely (allowing OpenSSH BEFORE enabling firewall)..."
  ufw allow OpenSSH >/dev/null
  ufw allow 22/tcp >/dev/null
  ufw allow 80/tcp >/dev/null
  ufw allow 443/tcp >/dev/null
  ufw --force enable >/dev/null
  ufw status verbose
}

prepare_directories() {
  mkdir -p "$APP_DIR" "$APP_DIR/backups" "$APP_DIR/.deploy-state"
  chmod 750 "$APP_DIR/backups" "$APP_DIR/.deploy-state"
  if [[ -n "${SUDO_USER:-}" ]]; then
    usermod -aG docker "$SUDO_USER" || true
    log_info "Added '$SUDO_USER' to docker group (takes effect on next login)."
  fi
}

acquire_source() {
  if [[ "${SKIP_SOURCE_ACQUISITION:-false}" == "true" ]]; then
    log_info "Skipping source acquisition (SKIP_SOURCE_ACQUISITION=true)."
    return 0
  fi
  "$SCRIPT_DIR/pull-source.sh" --dir "$APP_DIR"
}

main() {
  check_root_or_sudo
  check_ubuntu
  check_resources
  check_network_and_ports
  install_docker_official
  configure_firewall_safely
  prepare_directories
  acquire_source
  docker info >/dev/null
  docker compose version
  log_info "VPS bootstrap completed successfully."
  log_info "Next step: ./deploy/configure.sh"
}

main "$@"
