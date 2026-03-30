#!/usr/bin/with-contenv bashio
set -e

export ONTEC_BASE_URL="$(bashio::config 'base_url')"
export ONTEC_USERNAME="$(bashio::config 'username')"
export ONTEC_PASSWORD="$(bashio::config 'password')"
export ONTEC_METER="$(bashio::config 'meter')"
export ONTEC_INTERVAL_SECONDS="$(bashio::config 'interval_seconds')"
export ONTEC_TIMEOUT_SECONDS="$(bashio::config 'timeout_seconds')"
export ONTEC_VERIFY_SSL="$(bashio::config 'verify_ssl')"

export ONTEC_CURRENCY="$(bashio::config 'currency')"
export ONTEC_WATER_STEP1_LIMIT_KL="$(bashio::config 'water_step1_limit_kl')"
export ONTEC_WATER_STEP2_LIMIT_KL="$(bashio::config 'water_step2_limit_kl')"
export ONTEC_WATER_STEP3_LIMIT_KL="$(bashio::config 'water_step3_limit_kl')"
export ONTEC_WATER_STEP4_LIMIT_KL="$(bashio::config 'water_step4_limit_kl')"

export ONTEC_WATER_STEP1_RATE="$(bashio::config 'water_step1_rate')"
export ONTEC_WATER_STEP2_RATE="$(bashio::config 'water_step2_rate')"
export ONTEC_WATER_STEP3_RATE="$(bashio::config 'water_step3_rate')"
export ONTEC_WATER_STEP4_RATE="$(bashio::config 'water_step4_rate')"
export ONTEC_WATER_STEP5_RATE="$(bashio::config 'water_step5_rate')"

export ONTEC_SEWER_FACTOR="$(bashio::config 'sewer_factor')"
export ONTEC_STAND_SIZE_M2="$(bashio::config 'stand_size_m2')"
export ONTEC_SEWER_STAND_RATE_M2_EX_VAT="$(bashio::config 'sewer_stand_rate_m2_ex_vat')"
export ONTEC_VAT_RATE="$(bashio::config 'vat_rate')"

export ONTEC_LICENSE_SERVER_URL="$(bashio::config 'license_server_url')"
export ONTEC_LICENSE_EMAIL="$(bashio::config 'license_email')"
export ONTEC_LICENSE_KEY="$(bashio::config 'license_key')"
export SUPERVISOR_TOKEN="${SUPERVISOR_TOKEN}"

python3 /app/main.py
