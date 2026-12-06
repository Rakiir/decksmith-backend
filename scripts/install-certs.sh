#!/bin/bash

PARENT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$PARENT_DIR"
source ./scripts/logging.sh

mkdir -p certs

sudo apt install mkcert libnss3-tools -y
mkcert \
    -cert-file certs/localhost-crt.pem \
    -key-file certs/localhost-key.pem \
    localhost 127.0.0.1 ::1
mkcert -install