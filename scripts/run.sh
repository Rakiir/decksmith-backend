#!/bin/bash

# Script Orientation & Logging
PARENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PARENT_DIR"
source scripts/logging.sh

# Vars
ENV=""

# Input Validation
while [[ $# -gt 0 ]]; do
    case "$1" in
        --env)
            ENV="${2,,}"
            shift 2
            ;;
        *)
            red "- $0:  Unknown Argument Error!"
            red "      Arg: $1"
            red "      Value: $2"
            exit 1
            ;;
    esac
done

if [[ -z "$ENV" ]]; then
    red "ERROR:  --env is required"
    exit 2
fi

if [[ "$ENV" != "dev" && "$ENV" != "prod" ]]; then
    red "--env must be either dev or prod, was: $ENV"
    exit 3
fi

yellow "Starting Decksmith in ${ENV} Environment"
uv run decksmith-backend --env "$ENV"