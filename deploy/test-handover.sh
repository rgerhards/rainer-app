#!/usr/bin/env bash
# Run only in a local disposable Linux VM. Traefik needs the local Docker socket.
set -euo pipefail
export DOCKER_HOST=unix:///var/run/docker.sock
unset DOCKER_CONTEXT COMPOSE_FILE
export COMPOSE_PROJECT_NAME="handovertest$RANDOM$$"
project=$COMPOSE_PROJECT_NAME
ctx=$(mktemp -d)
trap 'rm -rf -- "$ctx"' EXIT
sed -n '/^bridge=rainerapp-handover$/,/^previous=/p' "$(dirname "$0")/release-remote.sh" |
    sed -e '/^previous=/d' -e "s/rainerapp-app-1/$project-app-1/g" \
        -e "s/rainerapp-handover/$project-handover/g" -e "s/edge_proxy/$project-net/g" \
        -e 's/rainerapp\.grf\.gerhards\.net/handover.invalid/g' > "$ctx/functions"
cd "$ctx"
source functions
test "$bridge" = "$project-handover"
cat > compose.yaml <<'YAML'
services:
  app:
    init: true
    image: python:3.12-slim
    environment:
      VERSION: ${RAINER_APP_VERSION}
    command:
      - sh
      - -ec
      - |
        cd /tmp
        mkdir anmeldung
        echo 'data-webauthn="login"' "$$VERSION" > anmeldung/index.html
        sleep 2
        exec python -m http.server 8137
    labels:
      traefik.enable: "true"
      traefik.docker.network: ${COMPOSE_PROJECT_NAME}-net
      traefik.http.routers.rainerapp.rule: Host(`handover.invalid`)
      traefik.http.routers.rainerapp.entrypoints: websecure
      traefik.http.routers.rainerapp.tls.certresolver: stepca
      traefik.http.routers.rainerapp.middlewares: rainerapp-lan,rainerapp-upload-limit
      traefik.http.middlewares.rainerapp-lan.ipallowlist.sourcerange: 0.0.0.0/0
      traefik.http.middlewares.rainerapp-upload-limit.buffering.maxrequestbodybytes: "13631488"
      traefik.http.services.rainerapp.loadbalancer.server.port: "8137"
  proxy:
    image: ${TEST_TRAEFIK:-traefik:v3.6.25}
    ports: ["127.0.0.1::443"]
    volumes: ["/var/run/docker.sock:/var/run/docker.sock:ro"]
    command:
      - --providers.docker=true
      - --providers.docker.exposedbydefault=false
      - --providers.docker.constraints=Label(`com.docker.compose.project`,`${COMPOSE_PROJECT_NAME}`)
      - --entrypoints.websecure.address=:443
      - --entrypoints.websecure.http.tls=true
networks:
  default:
    name: ${COMPOSE_PROJECT_NAME}-net
YAML
old=old
export RAINER_APP_VERSION=$old
cleanup() {
    touch done
    if [[ -n ${monitor:-} ]]; then wait "$monitor" || true; fi
    docker rm -f "$bridge" >/dev/null 2>&1 || true
    docker compose down -t 2
    rm -rf -- "$ctx"
}
trap cleanup EXIT
docker compose up -d
port=$(docker compose port proxy 443)
base=https://$port
https() { curl --noproxy '*' -ksS --max-time 4 -H 'Host: handover.invalid' "$@"; }
direct_check "$project-app-1"
route_check primary
(
    while [[ ! -f done ]]; do
        https -o /dev/null -w '%{http_code}\n' "$base/anmeldung/" || echo error
        sleep .03
    done
) > codes &
monitor=$!
bridge_up
for version in new old; do
    export RAINER_APP_VERSION=$version
    docker compose up -d --no-deps app
    direct_check
    bridge_down
    grep -qw "$version" login-response
    if [[ $version == new ]]; then bridge_enable; fi
done
bridge_cleanup
sleep 3
touch done
wait "$monitor"
monitor=
sort codes | uniq -c
grep -qx 200 codes
if grep -qvx 200 codes; then exit 1; fi
