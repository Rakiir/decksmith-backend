#!/bin/bash

# ANSI Colors
NC='\033[0m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
GREEN='\033[32m'
CYAN='\e[38;5;117m'
PURPLE='\e[38;5;93m'

# Color printing
function red() {
    printf "${RED}%s${NC}\n" "$1"
}

function yellow() {
    printf "${YELLOW}%s${NC}\n" "$1"
}

function cyan() {
    printf "${CYAN}%s${NC}\n" "$1"
}

function green() {
    printf "${GREEN}%s${NC}\n" "$1"
}

function purple() {
    printf "${PURPLE}%s${NC}\n" "$1"
}