#!/bin/bash

IMAGE_NAME=decksmith
VERSION=$(cat version.txt)

PARENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PARENT_DIR"
source ./scripts/logging.sh

function update_pyproject_version() {
    if python3 scripts/pyproject-version.py "$VERSION"; then
        green "Updated pyproject.toml project version number."
    else
        red "Failed to update pyproject.toml project version number."
    fi
}

yellow "build.sh: Building docker image for $IMAGE_NAME:$VERSION"
uv sync
update_pyproject_version
uv build
if docker build --no-cache --progress=plain -t "$IMAGE_NAME:$VERSION" .; then
    green "Successfully built image $IMAGE_NAME:$VERSION"
else
    red "Failed to build image $IMAGE_NAME:$VERSION"
fi