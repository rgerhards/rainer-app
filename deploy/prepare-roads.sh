#!/usr/bin/env bash
# Build a new offline road graph without touching a running router.
set -euo pipefail
if [[ $# != 2 || ! -s $1 || -e $2 ]]; then
    echo "Usage: bash prepare-roads.sh input.osm.pbf NEW_DIRECTORY" >&2
    exit 2
fi
image=ghcr.io/project-osrm/osrm-backend@sha256:855614a38f464b0558a2ad6eaa7cb8c139f39887da9b38b485ce453c6e6e6124
mkdir -- "$2"
target=$(realpath -- "$2")
cp -- "$1" "$target/roads.osm.pbf"
run() {
    docker run --rm --network none --user "$(id -u):$(id -g)" -v "$target:/data" "$image" "$@"
}
run osrm-extract -t 3 -p /opt/car.lua /data/roads.osm.pbf
run osrm-partition -t 3 /data/roads.osrm
run osrm-customize -t 3 /data/roads.osrm
