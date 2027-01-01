#!/usr/bin/env bash
# Run from the selected commit's extracted, minimal archive.
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin
export DOCKER_HOST=unix:///var/run/docker.sock
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_PROJECT_NAME
[[ $(hostname -s) == rg-ws && $(id -un) == rger ]]
[[ $1 =~ ^[0-9a-f]{40}$ && $2 =~ ^(check|apply|bootstrap)$ ]]
export VOICE_REVISION=$1 VOICE_HOME="$HOME/rainer-voice-pilot"
VOICE_UID=$(id -u)
VOICE_GID=$(id -g)
export VOICE_UID VOICE_GID
if [[ -f "$VOICE_HOME/diagnostic.token" ]]; then
    VOICE_DIAGNOSTIC_TOKEN=$(<"$VOICE_HOME/diagnostic.token")
    export VOICE_DIAGNOSTIC_TOKEN
fi
mode=$2
service=rainer-voice-pilot
dir=$PWD/deploy/voice-service
cert=$PWD/tasks/voice.pem
exec 9>"$HOME/.rainer-voice-deploy.lock"
flock -n 9 || { echo "Another voice deployment is running" >&2; exit 1; }
compose=(docker compose --env-file /dev/null -p "voice-${VOICE_REVISION:0:12}-$$" -f "$dir/compose.yaml")
"${compose[@]}" config -q
if [[ $mode == bootstrap ]]; then
    bash "$dir/models.sh" "$VOICE_HOME"
else
    (cd "$VOICE_HOME"; sha256sum -c "$dir/models.sha256")
fi
key=$VOICE_HOME/voice.key
[[ -f $key && ! -L $key && -O $key && $(stat -c %a "$key") == 600 ]] ||
    { echo "Restore rger-owned voice.key (0600) from protected backup first" >&2; exit 1; }
openssl x509 -in "$cert" -checkend 0 -noout
openssl verify -CAfile "$cert" -verify_ip 172.19.2.4 "$cert"
openssl x509 -in "$cert" -pubkey -noout > "$dir/public.pem"
openssl pkey -in "$key" -passin pass: -pubout | cmp - "$dir/public.pem"
old=$(docker ps -aq --no-trunc --filter "name=^/${service}$")
if [[ -n $old ]]; then
    docker inspect -f 'Current: {{.Id}} {{.State.Status}} {{.Config.Image}}' "$old"
    [[ $(docker inspect -f '{{.State.Running}}' "$old") == true ]] ||
        { echo "Existing service is stopped. Check manually." >&2; exit 1; }
    [[ $(docker port "$old" 18473/tcp) == 172.19.2.4:18473 ]]
    current=$(docker inspect -f '{{index .Config.Labels "net.gerhards.voice.revision"}}' "$old")
    if [[ $current == "$VOICE_REVISION" ]]; then
        docker exec "$old" python -B health.py
        echo "Already active and healthy"
        exit 0
    fi
elif [[ $mode == apply ]]; then
    echo "Missing service. Use -Apply -Bootstrap for the first installation." >&2
    exit 1
fi
echo "Target: $VOICE_REVISION ($mode)"
if [[ $mode == check ]]; then exit 0; fi
"${compose[@]}" build voice
# Avoid two resident model sets on the shared VM.
saved="${service}-previous-$(date -u +%Y%m%dT%H%M%SZ)-$$"
smoke="$saved-smoke"
rollback() {
    rc=$?
    trap - EXIT INT TERM
    set +e
    echo "Activation failed. Checking previous service." >&2
    if docker inspect "$smoke" >/dev/null 2>&1; then
        docker stop -t 15 "$smoke"
    fi
    candidate=$(docker ps -aq --no-trunc --filter "name=^/${service}$" \
        --filter "label=net.gerhards.voice.revision=$VOICE_REVISION")
    if [[ -n $candidate && $candidate != "$old" ]]; then
        docker stop -t 45 "$candidate"
        docker rename "$candidate" "${saved}-failed"
    fi
    if [[ -n $old ]]; then
        if [[ $(docker inspect -f '{{.Name}}' "$old") == "/$saved" ]]; then
            docker rename "$old" "$service" || echo "Rollback rename failed" >&2
        fi
        docker start "$old" || echo "Rollback start failed" >&2
        docker inspect -f 'Rollback: {{.Name}} {{.State.Status}}' "$old"
        # Older hand-launched containers lack health.py. Check the actual listener.
        docker exec "$old" python -B -c '
import socket, time
for _ in range(45):
    with socket.socket() as sock:
        if sock.connect_ex(("127.0.0.1", 18473)) == 0:
            break
    time.sleep(1)
else:
    raise SystemExit("Previous listener did not return")
' || echo "Rollback requires manual verification" >&2
    fi
    exit "$rc"
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
if [[ -n $old ]]; then
    docker stop -t 45 "$old"
    docker rename "$old" "$saved"
    echo "Previous container: $saved"
fi
timeout 150 "${compose[@]}" run --rm --name "$smoke" --no-deps -T voice nice -n 15 python -B smoke.py
"${compose[@]}" up -d --no-build --wait --wait-timeout 80 voice
docker exec "$service" python -B health.py
docker inspect -f 'Active: {{.Id}} {{.Config.Image}} {{.State.Health.Status}}' "$service"
trap - EXIT INT TERM
