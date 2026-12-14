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
start() { docker compose up -d --no-deps app energy-refresh </dev/null; }
finish() {
    rc=$?
    trap - EXIT INT TERM HUP
    if (( switched )); then
        echo "Reverting images to $old. Database unchanged by rollback."
        export RAINER_APP_VERSION=$old
        if start && running "$old" && login; then
            echo "Rollback checked"
        else
            echo "ROLLBACK FAILED - manual intervention required"
        fi
        rc=1
    fi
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
manage() { docker compose run --rm -T --no-deps app python manage.py "$@"; }
manage check
if [[ $mode == apply ]]; then manage migrate --check; else manage migrate --plan; fi
saved=$(mktemp -d backups/release-XXXXXXXX)
docker exec rainerapp-db-1 sh -ec 'pg_dump -Fc -Z1 -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$saved/database.dump"
docker exec -i rainerapp-db-1 pg_restore -l < "$saved/database.dump" >/dev/null
docker exec -i rainerapp-db-1 pg_restore -f /dev/null < "$saved/database.dump"
echo "Backup readable (not a restore test): $saved"
echo ready >&3
read -rt 90 answer <&4
test "$answer" = activate
if [[ $mode == migrate ]]; then
    if ! manage migrate --noinput || ! manage migrate --check; then
        echo "STOP: migrations may be partially applied. Old services retained."
        echo "Inspect showmigrations and reconcile with $saved/database.dump before retrying."
        exit 1
    fi
fi
switched=1
start
login
for path in urlaubshistorie tracks mittagessen gesundheit/diagramme gesundheit/trainings mittagessen/mobil; do
    test "$(https -o /dev/null -w '%{http_code}' "$base/$path/")" = 302
done
test "$(https -o /dev/null -w '%{http_code}' "$base/mittagessen/mobil/daten/")" = 401
test "$(docker exec rainerapp-app-1 sha256sum /app/lunch/rainer-lunch.apk | cut -d' ' -f1)" = "$apk"
for asset in css/app.css accounts/webauthn.js js/navigation.js js/map-background.js health/training-map.js timeline/detail-map.js lunch/lunch.css; do
    src="$ctx/static/$asset"
    if [[ ! -f $src ]]; then src="$ctx/${asset%%/*}/static/$asset"; fi
    https -f "$base/static/$asset" | cmp - "$src"
done
running "$RAINER_APP_VERSION"
sed -i "s/^RAINER_APP_VERSION=.*/RAINER_APP_VERSION=$RAINER_APP_VERSION/" .env
switched=0
echo "HTTPS and services verified: $rev"
