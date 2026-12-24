#!/usr/bin/env bash
set -euo pipefail

# Enforce Cloudflare-only IPv4 access to Docker-published HTTP/HTTPS ports (80/443)
# via DOCKER-USER and a dedicated CF-ORIGIN-GUARD chain. Never modifies SSH or host INPUT rules.

CHAIN="CF-ORIGIN-GUARD"
INSTALL_PATH="/usr/local/sbin/apply_cloudflare_firewall.sh"
SERVICE_PATH="/etc/systemd/system/cloudflare-origin-firewall.service"

CLOUDFLARE_IPV4_CIDRS=(
  "173.245.48.0/20"
  "103.21.244.0/22"
  "103.22.200.0/22"
  "103.31.4.0/22"
  "141.101.64.0/18"
  "108.162.192.0/18"
  "190.93.240.0/20"
  "188.114.96.0/20"
  "197.234.240.0/22"
  "198.41.128.0/17"
  "162.158.0.0/15"
  "104.16.0.0/13"
  "104.24.0.0/14"
  "172.64.0.0/13"
  "131.0.72.0/22"
)

detect_ext_iface() {
  if [[ -n "${EXT_IFACE:-}" ]]; then
    printf '%s\n' "$EXT_IFACE"
    return 0
  fi
  local iface
  iface="$(ip -o route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "dev") {print $(i+1); exit}}')"
  printf '%s\n' "${iface:-eth0}"
}

apply_firewall() {
  local ext_iface
  ext_iface="$(detect_ext_iface)"

  iptables -N "$CHAIN" 2>/dev/null || true
  iptables -F "$CHAIN"

  iptables -A "$CHAIN" -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN

  local cidr
  for cidr in "${CLOUDFLARE_IPV4_CIDRS[@]}"; do
    iptables -A "$CHAIN" -p tcp -m multiport --dports 80,443 -s "$cidr" -j RETURN
    iptables -A "$CHAIN" -p udp --dport 443 -s "$cidr" -j RETURN
  done

  iptables -A "$CHAIN" -p tcp -m multiport --dports 80,443 -j DROP
  iptables -A "$CHAIN" -p udp --dport 443 -j DROP
  iptables -A "$CHAIN" -j RETURN

  iptables -N DOCKER-USER 2>/dev/null || true

  local line
  local -a rule_args
  while IFS= read -r line; do
    if [[ "$line" == *"-j ${CHAIN}"* ]]; then
      read -r -a rule_args <<< "${line#-A }"
      iptables -D "${rule_args[@]}"
    fi
  done < <(iptables -S DOCKER-USER)

  iptables -I DOCKER-USER 1 -i "$ext_iface" -j "$CHAIN"
  echo "Applied ${CHAIN} in DOCKER-USER on interface ${ext_iface} (${#CLOUDFLARE_IPV4_CIDRS[@]} Cloudflare IPv4 CIDRs)."
}

install_systemd() {
  local src
  src="$(readlink -f "$0")"
  if [[ "$src" != "$INSTALL_PATH" ]]; then
    install -m 0755 "$src" "$INSTALL_PATH"
  else
    chmod 0755 "$INSTALL_PATH"
  fi

  cat <<'EOF' > "$SERVICE_PATH"
[Unit]
Description=Apply Cloudflare-only origin firewall rules in DOCKER-USER
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/apply_cloudflare_firewall.sh

[Install]
WantedBy=multi-user.target
EOF

  systemctl daemon-reload
  systemctl enable --now cloudflare-origin-firewall.service
  echo "Installed and started cloudflare-origin-firewall.service."
}

main() {
  case "${1:-}" in
    "")
      apply_firewall
      ;;
    --install-systemd)
      install_systemd
      ;;
    *)
      echo "Usage: $0 [--install-systemd]" >&2
      exit 2
      ;;
  esac
}

main "$@"
