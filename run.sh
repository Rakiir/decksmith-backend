#!/bin/bash
# Run Decksmith in Docker.
#
#   ./run.sh dev              hot reload: app on http://localhost:5173, API on :8080, Postgres on :5432
#   ./run.sh prod             production build: app on http://localhost:8080
#
# Options (after the mode):
#   -b, --build     rebuild images before starting
#   -d, --detach    run in the background (default for prod)
#   -f, --foreground  stay attached and stream logs (default for dev)
#   --stop          stop the containers (data is kept)
#   --logs          follow logs of running containers
#   --reset-db      stop and delete the database volume (all users and decks!)
#
# --env dev / --env prod also work, as in scripts/run.sh.

set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source scripts/compose-common.sh

MODE=""
ACTION=up
BUILD=()
DETACH=""

function usage() {
    sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --env)
            MODE=$(parse_mode "${2:-}") || { red "--env must be dev or prod"; exit 2; }
            shift 2
            ;;
        -b|--build) BUILD=(--build); shift ;;
        -d|--detach) DETACH=yes; shift ;;
        -f|--foreground) DETACH=no; shift ;;
        --stop) ACTION=stop; shift ;;
        --logs) ACTION=logs; shift ;;
        --reset-db) ACTION=reset; shift ;;
        -h|--help) usage; exit 0 ;;
        *)
            MODE=$(parse_mode "$1") || { red "Unknown argument: $1"; usage; exit 2; }
            shift
            ;;
    esac
done

if [[ -z "$MODE" ]]; then
    red "Choose a mode: ./run.sh dev or ./run.sh prod"
    usage
    exit 2
fi

# Prod needs a real secret key. Create .env with fresh secrets the first time.
function ensure_prod_secrets() {
    if [[ -n "${DECKSMITH_SECRET_KEY:-}" ]]; then
        return
    fi
    local key db_password
    key=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
    touch .env
    chmod 600 .env
    echo "DECKSMITH_SECRET_KEY=$key" >> .env
    export DECKSMITH_SECRET_KEY="$key"
    if [[ -z "${POSTGRES_PASSWORD:-}" ]]; then
        db_password=$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')
        echo "POSTGRES_PASSWORD=$db_password" >> .env
        export POSTGRES_PASSWORD="$db_password"
    fi
    yellow "Saved a new DECKSMITH_SECRET_KEY to .env (keep this file; never commit it)."
}

case "$ACTION" in
    stop)
        compose "$MODE" stop
        green "Stopped $MODE containers."
        ;;
    logs)
        compose "$MODE" logs -f
        ;;
    reset)
        read -r -p "Delete ALL $MODE users and decks? Type 'yes' to continue: " answer
        [[ "$answer" == "yes" ]] || { yellow "Cancelled."; exit 0; }
        compose "$MODE" down -v
        green "Removed $MODE containers and database volume."
        ;;
    up)
        check_repos
        [[ "$MODE" == "prod" ]] && ensure_prod_secrets
        [[ -z "$DETACH" ]] && { [[ "$MODE" == "prod" ]] && DETACH=yes || DETACH=no; }

        if [[ "$MODE" == "dev" ]]; then
            url="http://localhost:${DECKSMITH_DEV_PORT:-5173}"
        else
            url="http://localhost:${DECKSMITH_HTTP_PORT:-8080}"
        fi

        yellow "Starting Decksmith ($MODE)..."
        if [[ "$DETACH" == "yes" ]]; then
            compose "$MODE" up -d "${BUILD[@]}"
            green "Decksmith ($MODE) is running at $url"
            cyan "Logs: ./run.sh $MODE --logs    Stop: ./run.sh $MODE --stop"
        else
            cyan "Decksmith ($MODE) will be at $url once it starts. Ctrl+C stops it."
            compose "$MODE" up "${BUILD[@]}"
        fi
        ;;
esac
