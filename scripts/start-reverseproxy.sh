#!/bin/bash

sudo systemctl stop caddy
sudo setcap cap_net_bind_service=+ep $(which caddy)
caddy run --config Caddyfile