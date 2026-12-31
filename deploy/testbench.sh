#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 1 ]]; then
    printf 'Usage: bash deploy/testbench.sh REV\n' >&2
    exit 2
fi

if [[ $(uname -s) != Linux ]] || ! grep -qi microsoft /proc/sys/kernel/osrelease; then
    printf 'Run this testbench inside the local WSL Linux VM.\n' >&2
    exit 2
fi

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR
if [[ -f $repo/.git ]] && grep -Eq '^gitdir: [A-Za-z]:' "$repo/.git"; then
    GIT_DIR=$(wslpath -u "$(sed -e 's/^gitdir: //' -e 's/\r$//' "$repo/.git")")
    export GIT_DIR GIT_WORK_TREE="$repo"
fi
revision=$(git -C "$repo" rev-parse --verify --end-of-options "$1^{commit}")
tree=$(git -C "$repo" rev-parse "$revision^{tree}")
printf 'Revision %s\nTree %s\n' "$revision" "$tree"

testbench_dir=$(mktemp -d "${RAINER_TEST_TMPDIR:-/tmp}/rainerapp-testbench.XXXXXXXX")
container_id=
docker_local=(env -i "PATH=$PATH" "HOME=$testbench_dir" docker --host unix:///var/run/docker.sock)

cleanup() {
    local status=$?
    if [[ -n "$container_id" ]] && ! "${docker_local[@]}" rm --force --volumes "$container_id" >/dev/null; then
        printf 'Could not remove test PostgreSQL container %s.\n' "$container_id" >&2
        status=1
    fi
    if ! rm -rf -- "$testbench_dir"; then
        status=1
    fi
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

mkdir "$testbench_dir/source"
git -C "$repo" archive "$revision" | tar -xf - -C "$testbench_dir/source"
cd "$testbench_dir/source"

test_env=(env -i "PATH=$PATH" "HOME=$testbench_dir" LANG=C.UTF-8)
"${test_env[@]}" python3 -m venv "$testbench_dir/venv"
python="$testbench_dir/venv/bin/python"
"${test_env[@]}" "$python" -m pip --disable-pip-version-check install -q -r requirements.txt

password=$(openssl rand -hex 24)
fernet_key=$("${test_env[@]}" "$python" -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())')
# A tmpfs mount holds the database and avoids a persistent Docker volume.
container_id=$("${docker_local[@]}" run -d --tmpfs /var/lib/postgresql/data \
    -e "POSTGRES_PASSWORD=$password" -p 127.0.0.1::5432 postgres:17-alpine)
port=$("${docker_local[@]}" port "$container_id" 5432/tcp)

app_env=("${test_env[@]}"
    APP_DEV=1 APP_ORIGIN=https://localhost:18473
    'APP_MODULES=purchases health lunch vacations tracks timeline investments tasks water rain'
    DJANGO_SECRET_KEY=isolated-test-only "AUTH_FERNET_KEYS=$fernet_key"
    PGUSER=postgres PGDATABASE=postgres PGHOST=127.0.0.1
    "PGPORT=${port##*:}" "PGPASSWORD=$password")

# Probe the published TCP port so initialization through the internal socket
# cannot be mistaken for a ready database.
ready=false
for (( attempt = 0; attempt < 50; attempt++ )); do
    if "${app_env[@]}" "$python" -c 'import psycopg; psycopg.connect(connect_timeout=2).close()' >/dev/null 2>&1; then
        ready=true
        break
    fi
    sleep 1
done
if [[ "$ready" != true ]]; then
    printf 'Test PostgreSQL did not become ready.\n' >&2
    exit 1
fi

"${app_env[@]}" "$python" manage.py collectstatic --noinput -v 0
"${app_env[@]}" "$python" manage.py makemigrations --dry-run --check
"${app_env[@]}" "$python" manage.py migrate --noinput -v 0
"${app_env[@]}" "$python" manage.py test -v 1
