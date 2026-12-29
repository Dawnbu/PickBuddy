#!/usr/bin/env bash
# Offline, consistent snapshot. Restore only a trusted archive to a fresh installation.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077
project=${PB_PROJECT:-pickbuddy-prod}
action=${1:-}
archive=${2:?请指定归档文件路径}
case "$action" in
  backup)
    [[ -s secrets/services.env && ! -e $archive ]] || { echo "缺少原配置或归档已存在"; exit 1; }
    mode=ro ;;
  restore)
    [[ -f $archive && ! -e secrets ]] || { echo "仅允许恢复至无 secrets 目录的新安装"; exit 1; }
    mode=rw ;;
  *) echo 'snapshot.sh backup|restore /path/archive.tgz'; exit 2 ;;
esac
docker info --format "{{.ServerVersion}}" >/dev/null
mounts=()
for name in mysql ai mq redis knowledge cdc; do
  vol="${project}_$name"
  if docker volume inspect "$vol" >/dev/null 2>&1; then
    [[ $action == backup ]] || { echo "已有数据卷 $vol，拒绝覆盖"; exit 1; }
  else
    [[ $action == restore ]] || { echo "缺少数据卷 $vol"; exit 1; }
  fi
  mounts+=(-v "$vol:/snapshot/$name:$mode")
done
docker image inspect eclipse-temurin:21-jre >/dev/null 2>&1 || docker pull eclipse-temurin:21-jre
root=$(pwd -W 2>/dev/null || pwd)
mounts+=(-v "$root/secrets:/snapshot/secrets:$mode")
run=(docker run --rm -i --network none "${mounts[@]}" --entrypoint tar eclipse-temurin:21-jre --numeric-owner -C /snapshot)
if [[ $action == backup ]]; then
  running=$(docker ps -q --filter "label=com.docker.compose.project=$project")
  restart() {
    if [[ -n $running ]]; then bash deploy/production.sh start; fi
  }
  trap restart EXIT
  bash deploy/production.sh stop
  "${run[@]}" -czf - . > "$archive.partial"
  gzip -t "$archive.partial"
  mv "$archive.partial" "$archive"
else
  gzip -t "$archive"
  mkdir -m 700 secrets
  for name in mysql ai mq redis knowledge cdc; do
    docker volume create --label "com.docker.compose.project=$project" \
      --label "com.docker.compose.volume=$name" "${project}_$name" >/dev/null
  done
  "${run[@]}" -xzf - < "$archive"
fi
