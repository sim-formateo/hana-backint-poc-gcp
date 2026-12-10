#!/usr/bin/env bash
# Arranque del ambiente PISA cuando se enciende el Codespace.
# Lo llaman dos rutas, para que no dependa de una sola:
#   1) /usr/local/share/docker-init.sh (entrypoint del contenedor: sus procesos sobreviven)
#   2) postStartCommand del devcontainer
# demo/bootstrap.sh tiene candado (flock), así que si coinciden solo corre uno.
set -uo pipefail
cd /workspaces/hana-backint-poc-gcp 2>/dev/null || exit 0
for i in $(seq 1 30); do [ -f demo/bootstrap.sh ] && break; sleep 2; done
exec bash demo/bootstrap.sh
