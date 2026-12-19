#!/bin/bash
# Build the Decksmith Docker images (Postgres, backend, frontend).
#
#   ./build.sh            build dev and prod images
#   ./build.sh dev        only the dev images
#   ./build.sh prod       only the prod images (runs the frontend tests during the build)
#   ./build.sh --no-cache rebuild from scratch (combine with a mode)

set -euo pipefail
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source scripts/compose-common.sh

MODES=()
EXTRA=()

function usage() {
    sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --env)
            MODES+=("$(parse_mode "${2:-}")") || { red "--env must be dev or prod"; exit 2; }
            shift 2
            ;;
        --no-cache) EXTRA+=(--no-cache); shift ;;
        -h|--help) usage; exit 0 ;;
        *)
            mode=$(parse_mode "$1") || { red "Unknown argument: $1"; usage; exit 2; }
            MODES+=("$mode")
            shift
            ;;
    esac
done
[[ ${#MODES[@]} -eq 0 ]] && MODES=(dev prod)

check_repos

if python3 scripts/pyproject-version.py "$DECKSMITH_VERSION"; then
    green "pyproject.toml version set to $DECKSMITH_VERSION"
else
    red "Could not update the pyproject.toml version; building anyway."
fi

for mode in "${MODES[@]}"; do
    yellow "Building $mode images (version $DECKSMITH_VERSION)..."
    compose "$mode" build "${EXTRA[@]}"
    green "Built $mode images."
done

green "Done. Start the app with ./run.sh dev or ./run.sh prod"
