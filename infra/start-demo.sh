#!/bin/sh
set -eu
umask 077

if [ "$(id -u)" -eq 0 ]; then
    mkdir -p "$DEMO_STATE_DIR"
    chown copilot:copilot "$DEMO_STATE_DIR"
    set -- gosu copilot
else
    set --
fi

exec "$@" python -m uvicorn src.application.api:app --host 0.0.0.0 --port "${PORT:-8000}" \
    --workers 1 --no-proxy-headers --no-access-log --timeout-graceful-shutdown 110
