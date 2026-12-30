#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
project=${PB_PROJECT:-pickbuddy-prod}
envfile=secrets/services.env
compose() {
  local -a profile=()
  if [[ -f secrets/lowmem ]]; then profile=(-f deploy/lowmem.yaml); fi
  docker compose -p "$project" --env-file "$envfile" -f deploy/compose.yaml -f deploy/apps.yaml -f deploy/production.yaml "${profile[@]}" "$@"
}
init() {
  local ip=${1:?请指定服务器 IPv4 地址} port=${2:-8443}
  [[ $ip =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ && $port =~ ^[1-9][0-9]{0,4}$ && $port -le 65535 ]] || exit 2
  docker info --format "{{.ServerVersion}}" >/dev/null
  [[ -s secrets/admins.json ]] || { echo '请先放置私有的 secrets/admins.json'; exit 1; }
  mkdir -p secrets/{tls,providers}
  chmod 700 secrets secrets/{tls,providers}
  chmod 600 secrets/admins.json
  if [[ ! -f $envfile ]]; then
    for v in mysql ai mq redis knowledge cdc; do
      if docker volume inspect "${project}_$v" >/dev/null 2>&1; then
        echo '已有数据卷，必须恢复原 services.env'; exit 1
      fi
    done
    {
      for name in PB_DB PB_ROOT PB_INTERNAL; do
        printf '%s=%s\n' "$name" "$(openssl rand -hex 32)"
      done
      # Canal sends this value in MySQL's length-limited report-password field.
      echo "PB_CDC=$(openssl rand -hex 16)"
      echo "PROFILE_MASTER_KEY=$(openssl rand -base64 32)"
      echo 'MODEL_BASE_URL=https://ark.cn-beijing.volces.com/api/v3'
    } > "$envfile.tmp"
    mv "$envfile.tmp" "$envfile"
  fi
  [[ -f secrets/providers/.env ]] || cp deploy/providers.example secrets/providers/.env
  if [[ ! -f secrets/tls/server.crt ]]; then
    [[ ! -e secrets/tls/server.key ]] || { echo "已有私钥，缺少证书"; exit 1; }
    openssl req -x509 -newkey rsa:3072 -nodes -days 365 -subj "/CN=$ip" \
      -addext "subjectAltName=IP:$ip" -keyout secrets/tls/server.key -out secrets/tls/server.crt
  fi
  chmod 600 "$envfile" secrets/providers/.env secrets/tls/server.key
  openssl x509 -in secrets/tls/server.crt -checkend 0 -noout
  openssl x509 -in secrets/tls/server.crt -checkip "$ip" -noout | grep 'does match' >/dev/null || {
    echo '证书与 IP 不匹配，请先更换证书'; exit 1;
  }
  if [[ $ip == 127.* ]]; then export PB_LISTEN=127.0.0.1; fi
  printf '%s\n' "${PB_LISTEN:-0.0.0.0}" > secrets/listen
  export PB_PORT=$port
  printf '%s\n' "$port" > secrets/port
  printf '%s\n' "$ip" > secrets/ip
  openssl x509 -in secrets/tls/server.crt -noout -fingerprint -sha256
}
if [[ -s secrets/listen && -z "${PB_LISTEN:-}" ]]; then PB_LISTEN=$(cat secrets/listen); export PB_LISTEN; fi
if [[ -s secrets/port ]]; then PB_PORT=$(cat secrets/port); export PB_PORT; fi
source deploy/release.sh
if [[ -s secrets/current ]]; then select_images secrets/current; fi
case "${1:-}" in
  release) release ;;
  up)
    [[ ! -e secrets/current ]] || { echo "Use the release workflow for this installation"; exit 1; }
    init "${2:-}" "${3:-${PB_PORT:-8443}}"
    compose config -q
    compose build web server agent
    compose up -d --no-build --wait --wait-timeout 300
    compose exec -T server curl -fsS http://127.0.0.1:8027/api/health
    echo " https://$2:$PB_PORT/"
    ;;
  init) init "${2:-}" "${3:-${PB_PORT:-8443}}" ;;
  ps|logs|stop|start|config|exec) compose "$@" ;;
  *) echo 'production.sh up IPv4 [端口] | init IPv4 [端口] | release | ps | logs | stop | start'; exit 2 ;;
esac
