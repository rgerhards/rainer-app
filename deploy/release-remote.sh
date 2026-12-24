# Invoked by release.py inside the host lock. stdout is a two-phase protocol.
set -euo pipefail
umask 077
exec 3>&1 1>&2
rev=$1 mode=$2 apk=$3 bytes=$4
cd /srv/homeserver-core/system/compose/rainerapp
base=https://rainerapp.grf.gerhards.net
services=(rainerapp-app-1 rainerapp-energy-refresh-1)
running() {
    local service
    for service in "${services[@]}"; do
        test "$(docker inspect -f '{{.State.Running}} {{.Config.Image}}' "$service")" = "true local/rainer-app:$1" || return 1
    done
}
# A one-off web replica of the last known good image. Never duplicate the worker.
bridge=rainerapp-handover
owned=0
creating=0
probe='import http.client
c=http.client.HTTPConnection("127.0.0.1",8137,timeout=3)
c.request("GET","/anmeldung/",headers={"Host":"rainerapp.grf.gerhards.net","X-Forwarded-Proto":"https"})
r=c.getresponse()
raise SystemExit(0 if r.status==200 and b"data-webauthn=\"login\"" in r.read() else 1)'
direct_check() {
    local i
    for i in {1..30}; do
        if docker exec "${1:-rainerapp-app-1}" python -c "$probe" 2>/dev/null; then return 0; fi
        sleep 1
    done
    echo "Web readiness failed: ${1:-rainerapp-app-1}"
    return 1
}
route_check() {
    local expected=$1 i actual
    for i in {1..30}; do
        if https -f -D "$ctx/headers" "$base/anmeldung/" -o "$ctx/login-response" &&
            grep -q 'data-webauthn="login"' "$ctx/login-response"; then
            actual=primary
            if grep -qi '^X-Rainer-Handover: active' "$ctx/headers"; then actual=bridge; fi
            if [[ $actual == "$expected" ]]; then return 0; fi
        fi
        sleep 1
    done
    echo "Traefik did not select $expected"
    return 1
}
bridge_enable() {
    docker exec "$bridge" touch /tmp/route-ready && route_check bridge
}
bridge_up() {
    # Copy the actual router, network and all access/upload policies, never their secrets.
    # Fail closed if the live labels no longer match the supported topology.
    docker inspect -f '{{json .Config.Labels}}' rainerapp-app-1 | python3 -c '
import sys, json
labels = {k:v for k,v in json.load(sys.stdin).items() if k.startswith("traefik.")}
router = "traefik.http.routers.rainerapp."
if (labels.get(router+"middlewares") != "rainerapp-lan,rainerapp-upload-limit"
    or not labels.get("traefik.http.middlewares.rainerapp-lan.ipallowlist.sourcerange")
    or not labels.get("traefik.http.middlewares.rainerapp-upload-limit.buffering.maxrequestbodybytes")
    or labels.get("traefik.http.services.rainerapp.loadbalancer.server.port") != "8137"
    or labels.get(router+"rule") != "Host(`rainerapp.grf.gerhards.net`)"
    or labels.get(router+"entrypoints") != "websecure"
    or labels.get(router+"tls.certresolver") != "stepca"
    or labels.get("traefik.docker.network") != "edge_proxy"
    or labels.get("traefik.enable") != "true"):
    sys.exit("Unexpected Traefik configuration")
out = {}
for k,v in labels.items():
    if k.startswith(router) and k[len(router):] not in ("rule","entrypoints","tls.certresolver","middlewares"):
        sys.exit("Unsupported router option")
    out[k.replace(".rainerapp", ".rainerhandover")] = v.replace("rainerapp-", "rainerhandover-")
prefix = "traefik.http.routers.rainerhandover."
out[prefix+"priority"] = "1000"
out[prefix+"middlewares"] += ",handover-marker"
out["traefik.http.middlewares.handover-marker.headers.customresponseheaders.X-Rainer-Handover"] = "active"
print("services:\n  app:\n    restart: \"no\"\n    labels: !override " + json.dumps(out))
print("    healthcheck: " + json.dumps({"test":["CMD","test","-f","/tmp/route-ready"],"interval":"1s","timeout":"2s","retries":1}))
' > "$ctx/handover.yaml"
    creating=1
    RAINER_APP_VERSION="$old" docker compose -f compose.yaml -f "$ctx/handover.yaml" \
        run -d --no-deps --name "$bridge" --label "rainer.handover=${ctx##*/}" app
    owned=1
    creating=0
    direct_check "$bridge"
    bridge_enable
}
bridge_down() {
    docker exec "$bridge" rm -f /tmp/route-ready && route_check primary
}
bridge_cleanup() {
    if (( owned )); then
        docker stop -t 65 "$bridge" && docker rm "$bridge"
    fi
}
previous=$(docker inspect -f '{{index .Config.Labels "org.opencontainers.image.revision"}}' rainerapp-app-1)
[[ $previous =~ ^[0-9a-f]{40}$ ]]
old=${previous:0:12}
grep -Fxq "RAINER_APP_VERSION=$old" .env
running "$old"
echo "$previous" >&3
read -rt 90 answer
test "$answer" = verified
if [[ $mode == plan || $previous == "$rev" ]]; then
    echo "No changes ($mode)"
    exit 0
fi
[[ $mode == apply || $mode == migrate ]]
export RAINER_APP_VERSION=${rev:0:12}
[[ $RAINER_APP_VERSION != "$old" ]]
ctx=$(mktemp -d)
switched=0
https() { curl --connect-timeout 5 --max-time 25 --cacert "$ctx/ca.pem" -sS "$@"; }
login() {
    https --retry 6 --retry-all-errors -f "$base/anmeldung/" -o "$ctx/login-response" &&
        grep -q 'data-webauthn="login"' "$ctx/login-response"
}
start() { docker compose up -d --no-deps --timeout 65 app energy-refresh </dev/null; }
finish() {
    rc=$?
    trap - EXIT INT TERM HUP
    # A signal may arrive before Compose returns the new container ID. Only
    # clean up our own unadvertised replica, never another run's fallback.
    if (( creating )) && [[ $(docker inspect -f '{{index .Config.Labels "rainer.handover"}}' "$bridge" 2>/dev/null) == "${ctx##*/}" ]]; then
        owned=1
    fi
    if (( switched )); then
        echo "Reverting images to $old. Database unchanged by rollback."
        export RAINER_APP_VERSION=$old
        if bridge_enable && start && running "$old" && direct_check && bridge_down && login; then
            echo "Rollback checked"
        else
            echo "ROLLBACK FAILED - manual intervention required"
            echo "Keeping handover replica for recovery"
            owned=0
        fi
        rc=1
    elif (( owned )); then
        if ! bridge_down; then
            echo "Check handover replica manually before removal"
            owned=0
            rc=1
        fi
    fi
    bridge_cleanup || rc=1
    rm -rf -- "$ctx"
    exit "$rc"
}
trap finish EXIT
trap 'exit 1' INT TERM HUP
dd bs=1M iflag=count_bytes,fullblock count="$bytes" status=none | tar --no-same-owner -xf - -C "$ctx"
exec 4<&0 </dev/null
test "$(sha256sum "$ctx/lunch/rainer-lunch.apk" | cut -d' ' -f1)" = "$apk"
chmod 644 "$ctx/lunch/rainer-lunch.apk"
login
docker build --label "org.opencontainers.image.revision=$rev" -q -t "local/rainer-app:$RAINER_APP_VERSION" "$ctx"
manage() { docker compose run --rm -T --no-deps --label traefik.enable=false app python manage.py "$@"; }
manage check
if [[ $mode == apply ]]; then manage migrate --check; else manage migrate --plan; fi
release_dumps() {
    # Never follow links or match sidecars.
    find backups -regextype posix-extended -maxdepth 2 -type f \
        -regex 'backups/release-[A-Za-z0-9]{8}/deploy-no-google-health[.]dump' "$@" \
        -printf '%T@ %p\n' | sort -nr
}
reuse_backup=0
if [[ $mode == apply && -d backups && ! -L backups ]]; then
    release_dumps -size +0c > "$ctx/.available-dumps"
    mapfile -t available_dumps < "$ctx/.available-dumps"
    if (( ${#available_dumps[@]} >= 2 )); then
        read -r timestamp latest_dump <<< "${available_dumps[0]}"
        age=$(( $(date +%s) - ${timestamp%%.*} ))
        if (( age >= 0 && age <= 86400 )); then
            echo "Skipping new release backup and rotation: two deploy dumps without Google Health imports available, newest $latest_dump (${age}s old)"
            reuse_backup=1
        fi
    fi
fi
if (( ! reuse_backup )); then
    saved=$(mktemp -d backups/release-XXXXXXXX)
    # Keep schema, credentials and vaccinations. Omit cursors with the imported
    # rows so restored archives restart the backfill instead of skipping history.
    docker exec rainerapp-db-1 sh -ec 'pg_dump -Fc -Z1 \
        --exclude-table-data=public.health_archivemeasurement \
        --exclude-table-data=public.health_archivestream \
        --exclude-table-data=public.health_exerciseroute \
        --exclude-table-data=public.health_weightmeasurement \
        -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$saved/deploy-no-google-health.partial"
    docker exec -i rainerapp-db-1 pg_restore -l < "$saved/deploy-no-google-health.partial" >/dev/null
    docker exec -i rainerapp-db-1 pg_restore -f /dev/null < "$saved/deploy-no-google-health.partial"
    mv -- "$saved/deploy-no-google-health.partial" "$saved/deploy-no-google-health.dump"
    release_dumps ! -path "$saved/deploy-no-google-health.dump" > "$ctx/.previous-dumps"
    kept=0
    while read -r timestamp dump; do
        if (( ! kept )); then
            if docker exec -i rainerapp-db-1 pg_restore -f /dev/null < "$dump"; then
                kept=1
                continue
            fi
            echo "Unreadable backup retained: $dump"
            continue
        fi
        rm -- "$dump"
        rmdir --ignore-fail-on-non-empty -- "${dump%/*}"
    done < "$ctx/.previous-dumps"
    echo "Backup readable (without Google Health imports, not a restore test): $saved/deploy-no-google-health.dump"
fi
echo ready >&3
read -rt 90 answer <&4
test "$answer" = activate
if [[ $mode == migrate ]]; then
    if ! manage migrate --noinput || ! manage migrate --check; then
        echo "STOP: migrations may be partially applied. Old services retained."
        echo "Inspect showmigrations and reconcile with $saved/deploy-no-google-health.dump before retrying."
        exit 1
    fi
fi
direct_check rainerapp-app-1
bridge_up
switched=1
start
running "$RAINER_APP_VERSION"
direct_check
bridge_down
login
for path in urlaubshistorie tracks mittagessen gesundheit/diagramme gesundheit/trainings mittagessen/mobil; do
    test "$(https -o /dev/null -w '%{http_code}' "$base/$path/")" = 302
done
test "$(https -o /dev/null -w '%{http_code}' "$base/mittagessen/mobil/daten/")" = 401
test "$(docker exec rainerapp-app-1 sha256sum /app/lunch/rainer-lunch.apk | cut -d' ' -f1)" = "$apk"
for asset in css/app.css accounts/webauthn.js js/navigation.js js/map-background.js health/training-map.js timeline/detail-map.js lunch/lunch.css investments/investments.css; do
    src="$ctx/static/$asset"
    if [[ ! -f $src ]]; then src="$ctx/${asset%%/*}/static/$asset"; fi
    https -f "$base/static/$asset" | cmp - "$src"
done
running "$RAINER_APP_VERSION"
sed -i "s/^RAINER_APP_VERSION=.*/RAINER_APP_VERSION=$RAINER_APP_VERSION/" .env
switched=0
bridge_cleanup
owned=0
echo "HTTPS and services verified: $rev"
