#!/usr/bin/env bash
# Guía/automatización para acceso SSH a esta Raspberry Pi desde cualquier lugar.
# Opción recomendada: Tailscale (sin abrir puertos en el router).
set -euo pipefail

PI_USER="${PI_USER:-joy}"
PI_HOST="${PI_HOST:-raspberry.local}"
SSH_PORT="${SSH_PORT:-22}"

usage() {
  cat <<EOF
Uso:
  $0 tailscale-install     # instala Tailscale en la Pi (ejecutar en la Pi)
  $0 tailscale-up          # conecta la Pi a tu tailnet (ejecutar en la Pi)
  $0 show                  # muestra IP/estado para conectarte
  $0 ssh [user@host]       # abre SSH (por defecto ${PI_USER}@${PI_HOST})
  $0 web [host] [port]     # muestra URL del webserver AHT21B

Acceso remoto (recomendado, sin abrir puertos):
  1) En la Pi:    $0 tailscale-install && $0 tailscale-up
  2) En tu PC:    instala Tailscale con la MISMA cuenta
  3) Conectar:    ssh ${PI_USER}@<ip-tailscale-100.x.y.z>  (o nombre MagicDNS)
  4) Web:         http://<ip-tailscale>:8080/

Alternativa (router): reenviar TCP externo 2222 -> Pi:${SSH_PORT} + DDNS,
  luego: ssh -p 2222 ${PI_USER}@tu-dominio.ddns.net
  Recomendado: usar clave SSH y deshabilitar PasswordAuthentication en sshd.
EOF
}

need() { command -v "$1" >/dev/null 2>&1 || { echo "falta comando: $1" >&2; exit 1; }; }

cmd="${1:-help}"
case "$cmd" in
  tailscale-install)
    need curl
    curl -fsSL https://tailscale.com/install.sh | sh
    echo "tailscale instalado. Siguiente: $0 tailscale-up"
    ;;
  tailscale-up)
    need sudo
    sudo tailscale up
    sudo tailscale ip -4
    ;;
  show)
    echo "host local: ${PI_USER}@${PI_HOST}"
    if command -v tailscale >/dev/null 2>&1; then
      echo "tailscale ip: $(tailscale ip -4 2>/dev/null || echo 'no conectado')"
      tailscale status 2>/dev/null || true
    else
      echo "tailscale: no instalado"
    fi
    ;;
  ssh)
    target="${2:-${PI_USER}@${PI_HOST}}"
    exec ssh -p "${SSH_PORT}" "${target}"
    ;;
  web)
    host="${2:-${PI_HOST}}"
    port="${3:-8080}"
    echo "http://${host}:${port}/"
    echo "http://${host}:${port}/api/readings"
    ;;
  help|-h|--help) usage ;;
  *) echo "comando desconocido: $cmd" >&2; usage; exit 2 ;;
esac
