# shellcheck shell=bash
# Sourced by production.sh. Never execute data from the SSH connection as shell code.
select_images() {
  local revision contract web server agent extra digest
  read -r revision contract web server agent extra < "$1"
  [[ $revision =~ ^[0-9a-f]{40}$ && $contract =~ ^[0-9a-f]{64}$ && -z $extra ]] || exit 2
  for digest in "$web" "$server" "$agent"; do
    [[ $digest =~ ^sha256:[0-9a-f]{64}$ ]] || exit 2
  done
  export PB_WEB_IMAGE="ghcr.io/dawnbu/pickbuddy-web@$web"
  export PB_SERVER_IMAGE="ghcr.io/dawnbu/pickbuddy-server@$server"
  export PB_AGENT_IMAGE="ghcr.io/dawnbu/pickbuddy-agent@$agent"
}

apply_images() {
  select_images "$1"
  compose up -d --no-build --wait --wait-timeout 300 || return 1
  local ip addr
  ip=$(cat secrets/ip)
  addr=$PB_LISTEN
  if [[ $addr == 0.0.0.0 ]]; then addr=127.0.0.1; fi
  curl -fsS --max-time 10 --retry 3 --noproxy '*' --cacert secrets/tls/server.crt \
    --connect-to "$ip:$PB_PORT:$addr:$PB_PORT" "https://$ip:$PB_PORT/api/health"
}

release() {
  local request contract file image
  for file in services.env admins.json providers/.env tls/server.key tls/server.crt ip port listen; do
    [[ -f secrets/$file ]] || { echo "Missing $file. Run production.sh init first."; exit 1; }
  done
  mkdir secrets/release.lock || { echo 'Release already in progress'; exit 1; }
  trap 'rmdir secrets/release.lock' EXIT
  IFS= read -r request
  if [[ $request == rollback ]]; then
    [[ -s secrets/current && -s secrets/previous ]] || { echo 'No previous release'; exit 1; }
    request=$(cat secrets/previous)
  fi
  printf '%s\n' "$request" > secrets/candidate
  select_images secrets/candidate
  contract=$(bash deploy/fingerprint.sh)
  for file in secrets/candidate secrets/current; do
    if [[ -f $file && $(cut -d ' ' -f 2 "$file") != "$contract" ]]; then
      echo 'Deployment or schema changed. Back up and upgrade manually.'; exit 1
    fi
  done
  compose config -q
  for image in "$PB_WEB_IMAGE" "$PB_SERVER_IMAGE" "$PB_AGENT_IMAGE"; do
    docker pull "$image"
  done
  if ! apply_images secrets/candidate; then
    if [[ -s secrets/current ]]; then
      echo 'Health check failed. Restoring current release.'
      apply_images secrets/current || { echo 'Recovery failed. Inspect services immediately.'; exit 1; }
    else
      echo 'First deployment failed. No previous release to restore.'
    fi
    exit 1
  fi
  if [[ -s secrets/current ]] && ! cmp -s secrets/current secrets/candidate; then
    cp secrets/current secrets/previous.tmp
    mv secrets/previous.tmp secrets/previous
  fi
  mv secrets/candidate secrets/current
  echo " Running $(cut -d ' ' -f 1 secrets/current)"
}
