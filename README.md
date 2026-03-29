# Iteology Ontec Water Meter

Home Assistant local add-on that polls Ontec EnergyInsight and publishes Ontec sensor/binary_sensor states into Home Assistant via Supervisor Core API.

## Features
- Poll Ontec cloud usage endpoints
- Publishes `sensor.ontec_*` + `binary_sensor.ontec_*` entities used by existing dashboards/automations
- Ingress UI with health/status and manual poll
- Configurable in add-on options (username/password/meter/interval/timeout/SSL)

## Add-on path (HA OS)
`/addons/local/iteology_ontec_water_meter`

## Repo
https://github.com/cometrulz/iteology-ontec-water-meter
