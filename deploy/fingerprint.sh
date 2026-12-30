#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export LC_ALL=C
sha256sum deploy/{init.sh,compose.yaml,apps.yaml,production.yaml,lowmem.yaml,production.sh,release.sh,fingerprint.sh} \
  pickbuddy-server/src/main/resources/db/migration/*.sql pickbuddy-agent/market/storage.py |
  sha256sum | cut -d ' ' -f 1
