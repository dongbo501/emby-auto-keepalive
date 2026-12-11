#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
image=$(docker compose images -q console)
if [ -z "$image" ]; then
  echo '请先运行 docker compose up -d' >&2
  exit 1
fi
case "${1:-smoke}" in
  smoke)
    exec docker run --rm --init --network none --read-only \
      --tmpfs /tmp:size=64m,mode=1777 --mount type=volume,destination=/data \
      --mount type=volume,destination=/config \
      -v "$PWD/scripts/acceptance.py:/checks/acceptance.py:ro" \
      "$image" python -B /checks/acceptance.py
    ;;
  soak)
    mkdir -p artifacts
    result=$(mktemp "$PWD/artifacts/io-soak-$(date +%Y%m%d-%H%M%S)-XXXXXX")
    chmod 660 "$result"
    job=$(docker run -d --rm --init --network none --read-only --cpus 2 --memory 768m \
      --name "keepalive-io-test-$(date +%s)" --group-add "$(id -g)" \
      --tmpfs /tmp:size=64m,mode=1777 --mount type=volume,destination=/data \
      --mount type=volume,destination=/config -v "$result:/report:rw" \
      -v "$PWD/scripts/acceptance.py:/checks/acceptance.py:ro" \
      "$image" sh -c 'exec python -Bu /checks/acceptance.py --soak > /report 2>&1')
    printf '%s\n' "验收容器 $job" "结果 $result"
    ;;
  *) echo '用法：scripts/acceptance.sh [smoke|soak]' >&2; exit 2 ;;
esac
