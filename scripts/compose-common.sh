#!/bin/bash
# Shared by build.sh and run.sh. Expects to be sourced from the repo root.

source scripts/logging.sh

# Load .env so this script sees the same settings as docker compose.
if [[ -f .env ]]; then
    set -a
    # shellcheck disable=SC1091
    source .env
    set +a
fi

FRONTEND_DIR="${DECKSMITH_FRONTEND_DIR:-../decksmith-frontend}"
DB_DIR="${DECKSMITH_DB_DIR:-../decksmith-db}"
export DECKSMITH_VERSION="${DECKSMITH_VERSION:-$(cat version.txt)}"

if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
else
    red "Docker Compose was not found. Install Docker Desktop or the docker compose plugin."
    exit 1
fi

# Fail early, with the fix, when a sibling repo is missing.
function check_repos() {
    local missing=0
    if [[ ! -f "$FRONTEND_DIR/package.json" ]]; then
        red "Frontend repo not found at $FRONTEND_DIR"
        red "  git clone https://github.com/Rakiir/decksmith-frontend.git $FRONTEND_DIR"
        missing=1
    fi
    if [[ ! -d "$DB_DIR/db" ]]; then
        red "Database repo not found at $DB_DIR"
        red "  git clone https://github.com/Rakiir/decksmith-db.git $DB_DIR"
        missing=1
    fi
    if [[ $missing -ne 0 ]]; then
        red "Or set DECKSMITH_FRONTEND_DIR / DECKSMITH_DB_DIR in .env"
        exit 1
    fi
}

# compose <mode> <args...>: docker compose with the right files for dev or prod.
function compose() {
    local mode="$1"
    shift
    local files=(-f compose.yaml)
    if [[ "$mode" == "dev" ]]; then
        files+=(-f compose.dev.yaml)
    fi
    DECKSMITH_MODE="$mode" "${COMPOSE_CMD[@]}" "${files[@]}" "$@"
}

function parse_mode() {
    case "${1,,}" in
        dev|development) echo dev ;;
        prod|production) echo prod ;;
        *) return 1 ;;
    esac
}
