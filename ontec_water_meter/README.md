# Iteology Ontec Water Meter

Home Assistant local add-on that polls Ontec EnergyInsight and publishes Ontec usage + cost sensors via Supervisor Core API.

**Keywords:** home-assistant, addon, ontec, water, utility, meter, billing, tariff, licensing, ingress

## What changed (Ontec-only costs)
- Cost model is now inside the add-on config (no JHB-specific naming)
- Currency is selectable (`currency`)
- "Ontec MTD" renamed to **Ontec Meter** (`sensor.ontec_meter`)
- Unit cost sensors use selected currency per unit (`<CURRENCY>/kL`)
- Config help available in ingress (`/config-help`)
- Licensing UI/API is fully built into this Ontec add-on (independent UI/process)

## Licensing model
- 7-day trial supported (start/refresh from add-on UI/API)
- After trial, annual license is required
- Ontec licensing is independent in this add-on (its own UI/routes/process)
- License keys are cross-compatible across your Iteology add-ons (Ontec/WhatsApp)
- Ingress license actions:
  - Start/Refresh trial
  - Buy annual license (PayPal order flow)
  - Activate license key
  - Release license key

## Key entities
- `sensor.ontec_meter` — month-to-date meter usage (display name: Ontec Meter)
- `sensor.ontec_mtd_total_cost_ex_vat`
- `sensor.ontec_mtd_total_cost_inc_vat`
- `sensor.ontec_mtd_water_variable_ex_vat`
- `sensor.ontec_mtd_sewer_variable_ex_vat`
- `sensor.ontec_mtd_sewer_fixed_ex_vat`
- `sensor.ontec_water_cost_per_unit` (unit is `<CURRENCY>/kL`)
- `sensor.ontec_currency`
- `sensor.ontec_water_last_1_min`, `sensor.ontec_water_last_15_min`, `sensor.ontec_water_last_60_min`
- `binary_sensor.ontec_water_used_last_1_min`, `binary_sensor.ontec_water_used_last_15_min`, `binary_sensor.ontec_water_used_last_60_min`

Plus existing usage/leak/bridge sensors.

## Config inputs (add-on options)
- `currency`
- `water_step1_limit_kl` .. `water_step4_limit_kl`
- `water_step1_rate` .. `water_step5_rate`
- `sewer_factor`
- `stand_size_m2`
- `sewer_stand_rate_m2_ex_vat` (default `0.7865`)
- `vat_rate`

Sewer fixed cost ex VAT is calculated as:
`stand_size_m2 * sewer_stand_rate_m2_ex_vat`

## Energy Dashboard entities (Water)
Use these in **Settings → Dashboards → Energy → Water**:
- `sensor.ontec_energy_water_total_l` — monotonic total water consumption in liters (`total_increasing`)
- `sensor.ontec_energy_water_total_m3` — monotonic total water consumption in m³ (`total_increasing`)
- `sensor.ontec_energy_water_flow_rate_l_min` — current flow rate in L/min
- `sensor.ontec_energy_water_price_m3` — current blended price in selected currency per m³
- `sensor.ontec_energy_water_total_cost` — monotonic total cost in selected currency (`total_increasing`)

## Suggested dashboard graphs (addon entities only)
Usage trend graph:
```yaml
type: history-graph
title: Ontec Usage Trend
hours_to_show: 24
refresh_interval: 60
entities:
  - sensor.ontec_usage_today
  - sensor.ontec_meter
```

Ontec MTD Water graph:
```yaml
type: statistics-graph
title: Ontec MTD Water (L)
chart_type: line
period: hour
days_to_show: 7
stat_types:
  - mean
entities:
  - sensor.ontec_meter
```

## Endpoints
- `/` — human-readable status + sensors + config help
- `/sensors` — sensor catalog JSON
- `/config-help` — config input descriptions JSON
- `/health` — health JSON
