#!/usr/bin/with-contenv bashio
set -e

export ONTEC_BASE_URL="$(bashio::config 'base_url')"
export ONTEC_USERNAME="$(bashio::config 'username')"
export ONTEC_PASSWORD="$(bashio::config 'password')"
export ONTEC_METER="$(bashio::config 'meter')"
export ONTEC_INTERVAL_SECONDS="$(bashio::config 'interval_seconds')"
export ONTEC_TIMEOUT_SECONDS="$(bashio::config 'timeout_seconds')"
export ONTEC_VERIFY_SSL="$(bashio::config 'verify_ssl')"
export SUPERVISOR_TOKEN="${SUPERVISOR_TOKEN}"

python3 /app/main.py
