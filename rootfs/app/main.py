import os
import time
import json
import hashlib
import threading
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request, redirect

app = Flask(__name__)

SUPERVISOR_TOKEN = os.getenv("SUPERVISOR_TOKEN", "")
CORE_API = "http://supervisor/core/api"


def _env_or_default(name, default=None):
    v = os.getenv(name)
    if v is None:
        return default
    s = str(v).strip()
    if s == "" or s.lower() in ("null", "none"):
        return default
    return s


def _to_float(v, default):
    try:
        if v is None:
            return float(default)
        s = str(v).strip()
        if s == "" or s.lower() in ("null", "none"):
            return float(default)
        return float(s)
    except Exception:
        return float(default)


def _to_int(v, default):
    try:
        if v is None:
            return int(default)
        s = str(v).strip()
        if s == "" or s.lower() in ("null", "none"):
            return int(default)
        return int(float(s))
    except Exception:
        return int(default)


def _to_bool(v, default):
    if v is None:
        return bool(default)
    s = str(v).strip().lower()
    if s in ("true", "1", "yes", "on"):
        return True
    if s in ("false", "0", "no", "off"):
        return False
    return bool(default)


def _load_options_from_supervisor():
    if not SUPERVISOR_TOKEN:
        return {}
    try:
        r = requests.get(
            "http://supervisor/addons/self/info",
            headers={"Authorization": f"Bearer {SUPERVISOR_TOKEN}"},
            timeout=10,
        )
        r.raise_for_status()
        data = r.json().get("data", {})
        return data.get("options", {}) or {}
    except Exception:
        return {}


OPTS = _load_options_from_supervisor()

def _opt(name, env_name, default):
    if name in OPTS:
        return OPTS.get(name)
    return _env_or_default(env_name, default)


BASE_URL = str(_opt("base_url", "ONTEC_BASE_URL", "https://home.ontec.co.za/EnergyInsight")).rstrip("/")
USERNAME = str(_opt("username", "ONTEC_USERNAME", ""))
PASSWORD = str(_opt("password", "ONTEC_PASSWORD", ""))
METER = str(_opt("meter", "ONTEC_METER", ""))
INTERVAL = _to_int(_opt("interval_seconds", "ONTEC_INTERVAL_SECONDS", 120), 120)
TIMEOUT = _to_int(_opt("timeout_seconds", "ONTEC_TIMEOUT_SECONDS", 30), 30)
VERIFY_SSL = _to_bool(_opt("verify_ssl", "ONTEC_VERIFY_SSL", True), True)

# Cost model (Ontec-only, no JHB naming)
CURRENCY = str(_opt("currency", "ONTEC_CURRENCY", "ZAR")).upper()
WATER_STEP1_LIMIT_KL = _to_float(_opt("water_step1_limit_kl", "ONTEC_WATER_STEP1_LIMIT_KL", 6), 6)
WATER_STEP2_LIMIT_KL = _to_float(_opt("water_step2_limit_kl", "ONTEC_WATER_STEP2_LIMIT_KL", 10), 10)
WATER_STEP3_LIMIT_KL = _to_float(_opt("water_step3_limit_kl", "ONTEC_WATER_STEP3_LIMIT_KL", 15), 15)
WATER_STEP4_LIMIT_KL = _to_float(_opt("water_step4_limit_kl", "ONTEC_WATER_STEP4_LIMIT_KL", 30), 30)

WATER_STEP1_RATE = _to_float(_opt("water_step1_rate", "ONTEC_WATER_STEP1_RATE", 12.00), 12.00)
WATER_STEP2_RATE = _to_float(_opt("water_step2_rate", "ONTEC_WATER_STEP2_RATE", 20.00), 20.00)
WATER_STEP3_RATE = _to_float(_opt("water_step3_rate", "ONTEC_WATER_STEP3_RATE", 28.00), 28.00)
WATER_STEP4_RATE = _to_float(_opt("water_step4_rate", "ONTEC_WATER_STEP4_RATE", 35.00), 35.00)
WATER_STEP5_RATE = _to_float(_opt("water_step5_rate", "ONTEC_WATER_STEP5_RATE", 45.00), 45.00)

SEWER_FACTOR = _to_float(_opt("sewer_factor", "ONTEC_SEWER_FACTOR", 0.70), 0.70)
STAND_SIZE_M2 = _to_float(_opt("stand_size_m2", "ONTEC_STAND_SIZE_M2", 0.0), 0.0)
SEWER_STAND_RATE_M2_EX_VAT = _to_float(_opt("sewer_stand_rate_m2_ex_vat", "ONTEC_SEWER_STAND_RATE_M2_EX_VAT", 0.7865), 0.7865)
VAT_RATE = _to_float(_opt("vat_rate", "ONTEC_VAT_RATE", 0.15), 0.15)

LICENSE_SERVER_URL = str(_opt("license_server_url", "ONTEC_LICENSE_SERVER_URL", "https://walicense.webeology.app")).rstrip("/")
LICENSE_EMAIL = str(_opt("license_email", "ONTEC_LICENSE_EMAIL", ""))
LICENSE_KEY = str(_opt("license_key", "ONTEC_LICENSE_KEY", ""))

AUTH_DIR = "/config/baileys_auth"
SHARED_LICENSE_FILE = f"{AUTH_DIR}/license.json"
ACCUMULATOR_FILE = f"{AUTH_DIR}/ontec_accumulator.json"
WINDOW_HISTORY_FILE = f"{AUTH_DIR}/ontec_window_history.json"

state = {
    "ok": False,
    "last_error": None,
    "last_poll": None,
    "last_payload": None,
    "license": {
        "mode": "locked",
        "licensed": False,
        "trialActive": False,
        "reason": "not_checked",
        "expiresAt": None,
        "lastCheckedAt": None,
    },
}

CONFIG_CATALOG = [
    {"key": "currency", "description": "Currency code used for cost sensors, e.g. ZAR, USD, EUR."},
    {"key": "water_step1_limit_kl", "description": "Upper kL limit for water tariff step 1."},
    {"key": "water_step2_limit_kl", "description": "Upper kL limit for water tariff step 2."},
    {"key": "water_step3_limit_kl", "description": "Upper kL limit for water tariff step 3."},
    {"key": "water_step4_limit_kl", "description": "Upper kL limit for water tariff step 4. Above this uses step 5."},
    {"key": "water_step1_rate", "description": "Tariff rate for step 1 in selected currency per kL."},
    {"key": "water_step2_rate", "description": "Tariff rate for step 2 in selected currency per kL."},
    {"key": "water_step3_rate", "description": "Tariff rate for step 3 in selected currency per kL."},
    {"key": "water_step4_rate", "description": "Tariff rate for step 4 in selected currency per kL."},
    {"key": "water_step5_rate", "description": "Tariff rate above step 4 in selected currency per kL."},
    {"key": "sewer_factor", "description": "Multiplier applied to water variable cost to estimate sewer variable cost."},
    {"key": "stand_size_m2", "description": "Stand size in square meters used for sewer fixed cost."},
    {"key": "sewer_stand_rate_m2_ex_vat", "description": "Sewer fixed charge rate per square meter (ex VAT)."},
    {"key": "vat_rate", "description": "VAT fraction, e.g. 0.15 for 15%."},
]

SENSOR_CATALOG = [
    {"entity_id": "sensor.ontec_usage_today", "type": "sensor", "description": "Total usage since midnight (today)."},
    {"entity_id": "sensor.ontec_usage_yesterday", "type": "sensor", "description": "Total usage for yesterday."},
    {"entity_id": "sensor.ontec_usage_last_7_days", "type": "sensor", "description": "Rolling 7-day cumulative usage."},
    {"entity_id": "sensor.ontec_usage_last_30_days", "type": "sensor", "description": "Rolling 30-day cumulative usage."},
    {"entity_id": "sensor.ontec_meter", "type": "sensor", "description": "Ontec Meter month-to-date cumulative usage."},
    {"entity_id": "sensor.ontec_mtd_daily_average", "type": "sensor", "description": "Month-to-date average usage per day."},
    {"entity_id": "sensor.ontec_units", "type": "sensor", "description": "Units used by Ontec values (typically L)."},
    {"entity_id": "sensor.ontec_poll_time", "type": "sensor", "description": "Timestamp of the last successful poll."},
    {"entity_id": "sensor.ontec_last_reading_ms", "type": "sensor", "description": "Last Ontec meter reading timestamp (epoch ms)."},

    {"entity_id": "sensor.ontec_currency", "type": "sensor", "description": "Selected currency for cost model."},
    {"entity_id": "sensor.ontec_water_cost_per_unit", "type": "sensor", "description": "Blended water cost per kL in selected currency/kL."},
    {"entity_id": "sensor.ontec_mtd_water_variable_ex_vat", "type": "sensor", "description": "MTD water variable cost excluding VAT."},
    {"entity_id": "sensor.ontec_mtd_sewer_variable_ex_vat", "type": "sensor", "description": "MTD sewer variable cost excluding VAT."},
    {"entity_id": "sensor.ontec_mtd_sewer_fixed_ex_vat", "type": "sensor", "description": "MTD sewer fixed cost excluding VAT."},
    {"entity_id": "sensor.ontec_mtd_total_cost_ex_vat", "type": "sensor", "description": "MTD total water+sewer cost excluding VAT."},
    {"entity_id": "sensor.ontec_mtd_total_cost_inc_vat", "type": "sensor", "description": "MTD total water+sewer cost including VAT."},
    {"entity_id": "sensor.ontec_stand_size_m2", "type": "sensor", "description": "Configured stand size in square meters."},
    {"entity_id": "sensor.ontec_sewer_stand_rate_m2_ex_vat", "type": "sensor", "description": "Configured sewer stand rate per m² excluding VAT."},
    {"entity_id": "sensor.ontec_energy_water_total_m3", "type": "sensor", "description": "Monotonic total water consumption in m³ (Energy Dashboard compatible)."},
    {"entity_id": "sensor.ontec_energy_water_total_l", "type": "sensor", "description": "Monotonic total water consumption in liters (Energy Dashboard compatible)."},
    {"entity_id": "sensor.ontec_energy_water_flow_rate_l_min", "type": "sensor", "description": "Current water flow rate in L/min (Energy Dashboard compatible)."},
    {"entity_id": "sensor.ontec_energy_water_price_m3", "type": "sensor", "description": "Current blended water price in selected currency per m³."},
    {"entity_id": "sensor.ontec_energy_water_total_cost", "type": "sensor", "description": "Monotonic total water cost in selected currency (Energy Dashboard total cost compatible)."},
    {"entity_id": "sensor.ontec_water_last_1_min", "type": "sensor", "description": "Water consumed in the last 1 minute (L)."},
    {"entity_id": "sensor.ontec_water_last_15_min", "type": "sensor", "description": "Water consumed in the last 15 minutes (L)."},
    {"entity_id": "sensor.ontec_water_last_60_min", "type": "sensor", "description": "Water consumed in the last 60 minutes (L)."},

    {"entity_id": "binary_sensor.ontec_water_used_last_1_min", "type": "binary_sensor", "description": "On when any water was used in the last 1 minute."},
    {"entity_id": "binary_sensor.ontec_water_used_last_15_min", "type": "binary_sensor", "description": "On when any water was used in the last 15 minutes."},
    {"entity_id": "binary_sensor.ontec_water_used_last_60_min", "type": "binary_sensor", "description": "On when any water was used in the last 60 minutes."},
    {"entity_id": "binary_sensor.ontec_leak_detected", "type": "binary_sensor", "description": "On when Ontec reports a leak condition."},
    {"entity_id": "binary_sensor.ontec_bridge_error", "type": "binary_sensor", "description": "On when add-on polling/publishing has an error."},
]


def ensure_auth_dir():
    try:
        os.makedirs(AUTH_DIR, exist_ok=True)
    except Exception:
        pass


def load_shared_license_file():
    key = LICENSE_KEY
    email = LICENSE_EMAIL
    try:
        if os.path.exists(SHARED_LICENSE_FILE):
            with open(SHARED_LICENSE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            key = key or str(data.get("license_key") or "").strip()
            email = email or str(data.get("email") or "").strip()
    except Exception:
        pass
    return key, email


def save_shared_license_file(key, email):
    ensure_auth_dir()
    try:
        with open(SHARED_LICENSE_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "license_key": key or "",
                "email": email or "",
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }, f, indent=2)
    except Exception:
        pass


def load_accumulator():
    ensure_auth_dir()
    try:
        if os.path.exists(ACCUMULATOR_FILE):
            with open(ACCUMULATOR_FILE, "r", encoding="utf-8") as f:
                d = json.load(f)
                return {
                    "last_mtd_m3": float(d.get("last_mtd_m3", 0.0) or 0.0),
                    "last_poll_ts": float(d.get("last_poll_ts", 0.0) or 0.0),
                    "lifetime_m3": float(d.get("lifetime_m3", 0.0) or 0.0),
                    "last_mtd_total_inc_vat": float(d.get("last_mtd_total_inc_vat", 0.0) or 0.0),
                    "lifetime_cost": float(d.get("lifetime_cost", 0.0) or 0.0),
                }
    except Exception:
        pass
    return {
        "last_mtd_m3": 0.0,
        "last_poll_ts": 0.0,
        "lifetime_m3": 0.0,
        "last_mtd_total_inc_vat": 0.0,
        "lifetime_cost": 0.0,
    }


def save_accumulator(acc):
    ensure_auth_dir()
    try:
        with open(ACCUMULATOR_FILE, "w", encoding="utf-8") as f:
            json.dump(acc, f, indent=2)
    except Exception:
        pass


def load_window_history():
    ensure_auth_dir()
    try:
        if os.path.exists(WINDOW_HISTORY_FILE):
            with open(WINDOW_HISTORY_FILE, "r", encoding="utf-8") as f:
                rows = json.load(f)
                out = []
                for r in rows:
                    out.append((float(r.get("ts", 0) or 0), float(r.get("m3", 0) or 0)))
                return out
    except Exception:
        pass
    return []


def save_window_history(rows):
    ensure_auth_dir()
    try:
        with open(WINDOW_HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump([{"ts": t, "m3": m} for t, m in rows], f, indent=2)
    except Exception:
        pass


def read_core_uuid_raw():
    candidates = ["/config/.storage/core.uuid", "/homeassistant/.storage/core.uuid"]
    for p in candidates:
        try:
            if not os.path.exists(p):
                continue
            raw = open(p, "r", encoding="utf-8").read()
            try:
                j = json.loads(raw)
                v = str((j.get("data") or {}).get("uuid") or j.get("uuid") or "").strip()
                if v:
                    return v
            except Exception:
                pass
        except Exception:
            pass
    return ""


def instance_fingerprint():
    core_uuid = read_core_uuid_raw()
    base = core_uuid or f"fallback-{METER}-{BASE_URL}"
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def license_api_post(route, payload):
    url = f"{LICENSE_SERVER_URL}{route}"
    r = requests.post(url, json=payload, timeout=20)
    r.raise_for_status()
    return r.json()


def license_allows_polling():
    return bool(state.get("license", {}).get("licensed") or state.get("license", {}).get("trialActive"))


def refresh_license_state():
    key, email = load_shared_license_file()
    state["license"]["lastCheckedAt"] = datetime.now(timezone.utc).isoformat()
    state["license"]["licensed"] = False
    state["license"]["trialActive"] = False
    state["license"]["expiresAt"] = None
    state["license"]["mode"] = "locked"
    state["license"]["reason"] = "license_required"

    if not LICENSE_SERVER_URL:
        state["license"]["reason"] = "license_server_not_configured"
        return False

    fp = instance_fingerprint()

    if key:
        try:
            out = license_api_post("/api/license/validate", {
                "license_key": key,
                "instance_fingerprint": fp,
            })
            if out.get("licensed"):
                state["license"]["licensed"] = True
                state["license"]["mode"] = "licensed"
                state["license"]["expiresAt"] = out.get("expires_at")
                state["license"]["reason"] = None
                save_shared_license_file(key, email)
                return True
            if out.get("trial_active"):
                state["license"]["trialActive"] = True
                state["license"]["mode"] = "trial"
                state["license"]["expiresAt"] = out.get("trial_ends_at")
                state["license"]["reason"] = None
                save_shared_license_file(key, email)
                return True
            state["license"]["reason"] = out.get("error") or "license_invalid"
        except Exception as e:
            state["license"]["reason"] = f"license_validate_error: {e}"

    try:
        out = license_api_post("/api/trial/start", {
            "instance_fingerprint": fp,
            "email": email or "",
        })
        if out.get("trial_active"):
            state["license"]["trialActive"] = True
            state["license"]["mode"] = "trial"
            state["license"]["expiresAt"] = out.get("trial_ends_at")
            state["license"]["reason"] = None
            save_shared_license_file(key, email)
            return True
    except Exception as e:
        state["license"]["reason"] = f"trial_error: {e}"

    return False


def ha_set_state(entity_id, value, attrs=None):
    headers = {
        "Authorization": f"Bearer {SUPERVISOR_TOKEN}",
        "Content-Type": "application/json",
    }
    payload = {"state": str(value), "attributes": attrs or {}}
    r = requests.post(f"{CORE_API}/states/{entity_id}", headers=headers, json=payload, timeout=20)
    r.raise_for_status()


def fmt(d):
    return d.strftime("%Y/%m/%d %H:%M")


def login_session():
    s = requests.Session()
    s.verify = VERIFY_SSL
    s.headers.update({"User-Agent": "Mozilla/5.0 (Iteology-Ontec-Addon)"})

    r = s.get(f"{BASE_URL}/index.html", timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    csrf_login = soup.find("input", {"name": "_csrf"}).get("value")

    r = s.post(
        f"{BASE_URL}/j_spring_security_check",
        data={"j_username": USERNAME, "j_password": PASSWORD, "_csrf": csrf_login},
        timeout=TIMEOUT,
        allow_redirects=True,
    )
    r.raise_for_status()

    r = s.get(f"{BASE_URL}/secure/usage.html", timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    csrf_usage = soup.find("meta", {"name": "_csrf"}).get("content")
    return s, csrf_usage


def usage(s, csrf, start_dt, end_dt):
    r = s.post(
        f"{BASE_URL}/secure/usage.html",
        data={"meterNum": METER, "start": fmt(start_dt), "end": fmt(end_dt)},
        headers={"X-CSRF-TOKEN": csrf},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    return r.json()


def usage_to_kl(value, units):
    v = float(value or 0)
    u = (units or "L").upper()
    if u in ("KL", "Kℓ"):
        return v
    if u in ("L", "LT", "LITRE", "LITER"):
        return v / 1000.0
    return v / 1000.0


def stepped_water_cost(usage_kl):
    limits = [WATER_STEP1_LIMIT_KL, WATER_STEP2_LIMIT_KL, WATER_STEP3_LIMIT_KL, WATER_STEP4_LIMIT_KL]
    rates = [WATER_STEP1_RATE, WATER_STEP2_RATE, WATER_STEP3_RATE, WATER_STEP4_RATE, WATER_STEP5_RATE]

    u = max(0.0, float(usage_kl))
    bands = []
    prev = 0.0
    for lim in limits:
        bands.append(max(0.0, lim - prev))
        prev = lim

    remaining = u
    total = 0.0
    for i, band in enumerate(bands):
        take = min(remaining, band)
        total += take * rates[i]
        remaining -= take
        if remaining <= 0:
            return total

    if remaining > 0:
        total += remaining * rates[4]
    return total


def publish(today, yday, d7, d30):
    units = (today.get("units") or "L").upper()

    def put(eid, val, name, unit=None, extra=None):
        attrs = {"friendly_name": name}
        if unit:
            attrs["unit_of_measurement"] = unit
        if extra:
            attrs.update(extra)
        ha_set_state(eid, val, attrs)

    usage_today = float(today.get("usageTotal", 0) or 0)
    usage_yday = float(yday.get("usageTotal", 0) or 0)
    usage_7 = float(d7.get("usageTotal", 0) or 0)
    usage_30 = float(d30.get("usageTotal", 0) or 0)
    meter_mtd = float(today.get("mtdUsageTotal", 0) or 0)

    put("sensor.ontec_usage_today", usage_today, "Ontec Usage Today", units)
    put("sensor.ontec_usage_yesterday", usage_yday, "Ontec Usage Yesterday", units)
    put("sensor.ontec_usage_last_7_days", usage_7, "Ontec Usage Last 7 Days", units)
    put("sensor.ontec_usage_last_30_days", usage_30, "Ontec Usage Last 30 Days", units)

    # New naming requested
    put("sensor.ontec_meter", meter_mtd, "Ontec Meter", units)
    # Keep compatibility sensor id for existing cards, but rename friendly text
    put("sensor.ontec_mtd_usage_total", meter_mtd, "Ontec Meter", units)

    put("sensor.ontec_units", units, "Ontec Units")
    put("sensor.ontec_mtd_daily_average", round(meter_mtd / max(datetime.now().day, 1), 2), "Ontec Daily Average", units)

    # Cost model
    usage_mtd_kl = usage_to_kl(meter_mtd, units)
    water_var_ex_vat = stepped_water_cost(usage_mtd_kl)
    sewer_var_ex_vat = water_var_ex_vat * max(0.0, SEWER_FACTOR)
    sewer_fixed_ex_vat = max(0.0, STAND_SIZE_M2) * max(0.0, SEWER_STAND_RATE_M2_EX_VAT)
    total_ex_vat = water_var_ex_vat + sewer_var_ex_vat + sewer_fixed_ex_vat
    total_inc_vat = total_ex_vat * (1.0 + max(0.0, VAT_RATE))

    # Energy Dashboard compatible accumulators (monotonic totals)
    now_ts = time.time()
    acc = load_accumulator()

    # lifetime volume from monthly-reset meter mtd value
    last_mtd_m3 = float(acc.get("last_mtd_m3", 0.0) or 0.0)
    delta_m3 = usage_mtd_kl - last_mtd_m3
    if delta_m3 < 0:  # month rollover/reset
        delta_m3 = usage_mtd_kl
    lifetime_m3 = max(0.0, float(acc.get("lifetime_m3", 0.0) or 0.0) + max(0.0, delta_m3))

    # flow estimate from mtd delta over poll time
    last_poll_ts = float(acc.get("last_poll_ts", 0.0) or 0.0)
    dt_min = max((now_ts - last_poll_ts) / 60.0, 0.0) if last_poll_ts > 0 else 0.0
    flow_l_min = ((delta_m3 * 1000.0) / dt_min) if dt_min > 0 else 0.0

    # lifetime cost from monthly-reset MTD total inc VAT
    last_mtd_cost = float(acc.get("last_mtd_total_inc_vat", 0.0) or 0.0)
    delta_cost = total_inc_vat - last_mtd_cost
    if delta_cost < 0:  # month rollover/reset
        delta_cost = total_inc_vat
    lifetime_cost = max(0.0, float(acc.get("lifetime_cost", 0.0) or 0.0) + max(0.0, delta_cost))

    acc["last_mtd_m3"] = float(usage_mtd_kl)
    acc["last_poll_ts"] = float(now_ts)
    acc["lifetime_m3"] = float(lifetime_m3)
    acc["last_mtd_total_inc_vat"] = float(total_inc_vat)
    acc["lifetime_cost"] = float(lifetime_cost)
    save_accumulator(acc)

    ccy_per_kl = f"{CURRENCY}/kL"
    put("sensor.ontec_currency", CURRENCY, "Ontec Currency")
    put("sensor.ontec_water_cost_per_unit", round(water_var_ex_vat / usage_mtd_kl, 4) if usage_mtd_kl > 0 else 0, "Ontec Water Cost", ccy_per_kl)
    put("sensor.ontec_mtd_water_variable_ex_vat", round(water_var_ex_vat, 2), "Ontec Water Cost Ex VAT", CURRENCY)
    put("sensor.ontec_mtd_sewer_variable_ex_vat", round(sewer_var_ex_vat, 2), "Ontec Sewer Variable Ex VAT", CURRENCY)
    put("sensor.ontec_mtd_sewer_fixed_ex_vat", round(sewer_fixed_ex_vat, 2), "Ontec Sewer Fixed Ex VAT", CURRENCY)
    put("sensor.ontec_mtd_total_cost_ex_vat", round(total_ex_vat, 2), "Ontec Total Cost Ex VAT", CURRENCY)
    put("sensor.ontec_mtd_total_cost_inc_vat", round(total_inc_vat, 2), "Ontec Total Cost Inc VAT", CURRENCY)

    # Energy Dashboard compatible entities
    unit_m3 = "m\u00b3"
    put("sensor.ontec_energy_water_total_m3", round(lifetime_m3, 6), "Ontec Water Total", unit_m3, {
        "device_class": "water",
        "state_class": "total_increasing",
    })
    put("sensor.ontec_energy_water_total_l", round(lifetime_m3 * 1000.0, 3), "Ontec Water Total (L)", "L", {
        "device_class": "water",
        "state_class": "total_increasing",
    })
    put("sensor.ontec_energy_water_flow_rate_l_min", round(max(0.0, flow_l_min), 3), "Ontec Water Flow Rate", "L/min", {
        "state_class": "measurement",
    })
    put("sensor.ontec_energy_water_price_m3", round((water_var_ex_vat / usage_mtd_kl), 4) if usage_mtd_kl > 0 else 0, "Ontec Water Price", f"{CURRENCY}/{unit_m3}", {
        "state_class": "measurement",
    })
    put("sensor.ontec_energy_water_total_cost", round(lifetime_cost, 2), "Ontec Water Total Cost", CURRENCY, {
        "device_class": "monetary",
        "state_class": "total_increasing",
    })

    # Windowed usage directly from add-on (no local HA templates required)
    hist = load_window_history()
    hist.append((now_ts, float(lifetime_m3)))
    cutoff = now_ts - (65 * 60)
    hist = [(t, m) for (t, m) in hist if t >= cutoff]

    def delta_l(window_minutes):
        if not hist:
            return 0.0
        now_m3 = hist[-1][1]
        thresh = now_ts - (window_minutes * 60)
        prev = None
        for t, m in hist:
            if t <= thresh:
                prev = m
        if prev is None:
            prev = hist[0][1]
        return max(0.0, (now_m3 - prev) * 1000.0)

    w1 = round(delta_l(1), 3)
    w15 = round(delta_l(15), 3)
    w60 = round(delta_l(60), 3)
    save_window_history(hist)

    put("sensor.ontec_water_last_1_min", w1, "Ontec Water Last 1 Min", "L", {"state_class": "measurement"})
    put("sensor.ontec_water_last_15_min", w15, "Ontec Water Last 15 Min", "L", {"state_class": "measurement"})
    put("sensor.ontec_water_last_60_min", w60, "Ontec Water Last 60 Min", "L", {"state_class": "measurement"})
    ha_set_state("binary_sensor.ontec_water_used_last_1_min", "on" if w1 > 0 else "off", {"friendly_name": "Ontec Water Used Last 1 Min"})
    ha_set_state("binary_sensor.ontec_water_used_last_15_min", "on" if w15 > 0 else "off", {"friendly_name": "Ontec Water Used Last 15 Min"})
    ha_set_state("binary_sensor.ontec_water_used_last_60_min", "on" if w60 > 0 else "off", {"friendly_name": "Ontec Water Used Last 60 Min"})

    # Publish effective tariff inputs to dashboard-visible sensors
    put("sensor.ontec_water_step1_rate", WATER_STEP1_RATE, "Ontec Water Step 1 Rate", ccy_per_kl)
    put("sensor.ontec_water_step2_rate", WATER_STEP2_RATE, "Ontec Water Step 2 Rate", ccy_per_kl)
    put("sensor.ontec_water_step3_rate", WATER_STEP3_RATE, "Ontec Water Step 3 Rate", ccy_per_kl)
    put("sensor.ontec_water_step4_rate", WATER_STEP4_RATE, "Ontec Water Step 4 Rate", ccy_per_kl)
    put("sensor.ontec_water_step5_rate", WATER_STEP5_RATE, "Ontec Water Step 5 Rate", ccy_per_kl)
    put("sensor.ontec_stand_size_m2", STAND_SIZE_M2, "Ontec Stand Size", "m²")
    put("sensor.ontec_sewer_stand_rate_m2_ex_vat", SEWER_STAND_RATE_M2_EX_VAT, "Ontec Sewer Stand Rate Ex VAT", f"{CURRENCY}/m²")

    leak = bool(today.get("leakDetected", False))
    ha_set_state("binary_sensor.ontec_leak_detected", "on" if leak else "off", {
        "friendly_name": "Ontec Leak Detected",
        "device_class": "problem"
    })

    put("sensor.ontec_poll_time", datetime.now().isoformat(), "Ontec Poll Time")
    lr = today.get("lastReadingForMeter")
    if lr is not None:
        put("sensor.ontec_last_reading_ms", lr, "Ontec Last Reading (Epoch ms)")

    ha_set_state("binary_sensor.ontec_bridge_error", "off", {"friendly_name": "Ontec Bridge Error"})


def poll_once():
    if not USERNAME or not PASSWORD:
        raise RuntimeError("Missing username/password in add-on options")
    if not SUPERVISOR_TOKEN:
        raise RuntimeError("Missing SUPERVISOR_TOKEN")
    if not refresh_license_state():
        raise RuntimeError(f"License required: {state['license'].get('reason')}")

    now = datetime.now()
    s, csrf = login_session()
    t0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    y0 = t0 - timedelta(days=1)
    y1 = t0 - timedelta(minutes=1)

    today = usage(s, csrf, t0, now)
    yday = usage(s, csrf, y0, y1)
    d7 = usage(s, csrf, now - timedelta(days=6), now)
    d30 = usage(s, csrf, now - timedelta(days=30), now)

    publish(today, yday, d7, d30)
    state["ok"] = True
    state["last_error"] = None
    state["last_poll"] = datetime.now().isoformat()
    state["last_payload"] = today


def poll_loop():
    while True:
        try:
            poll_once()
        except Exception as e:
            state["ok"] = False
            state["last_error"] = str(e)
            state["last_poll"] = datetime.now().isoformat()
            try:
                ha_set_state("binary_sensor.ontec_bridge_error", "on", {
                    "friendly_name": "Ontec Bridge Error",
                    "detail": str(e),
                })
            except Exception:
                pass
        time.sleep(max(30, INTERVAL))


@app.get("/sensors")
@app.get("/water/sensors")
def sensors_catalog():
    return jsonify({
        "ok": True,
        "count": len(SENSOR_CATALOG),
        "entities": SENSOR_CATALOG,
    })


@app.get("/config-help")
@app.get("/water/config-help")
def config_help():
    return jsonify({
        "ok": True,
        "config_inputs": CONFIG_CATALOG,
        "current": {
            "currency": CURRENCY,
            "water_step1_limit_kl": WATER_STEP1_LIMIT_KL,
            "water_step2_limit_kl": WATER_STEP2_LIMIT_KL,
            "water_step3_limit_kl": WATER_STEP3_LIMIT_KL,
            "water_step4_limit_kl": WATER_STEP4_LIMIT_KL,
            "water_step1_rate": WATER_STEP1_RATE,
            "water_step2_rate": WATER_STEP2_RATE,
            "water_step3_rate": WATER_STEP3_RATE,
            "water_step4_rate": WATER_STEP4_RATE,
            "water_step5_rate": WATER_STEP5_RATE,
            "sewer_factor": SEWER_FACTOR,
            "stand_size_m2": STAND_SIZE_M2,
            "sewer_stand_rate_m2_ex_vat": SEWER_STAND_RATE_M2_EX_VAT,
            "vat_rate": VAT_RATE,
        }
    })


@app.post("/license/start-trial")
@app.post("/water/license/start-trial")
def api_start_trial():
    try:
        key, email = load_shared_license_file()
        body = request.get_json(silent=True) or {}
        email = str(body.get("email") or email or "").strip()
        save_shared_license_file(key, email)
        refresh_license_state()
        return jsonify({"ok": True, "license": state.get("license")})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/license/create-order")
@app.post("/water/license/create-order")
def api_create_order():
    try:
        if not LICENSE_SERVER_URL:
            return jsonify({"ok": False, "error": "license_server_url_not_configured"}), 400
        key, email = load_shared_license_file()
        body = request.get_json(silent=True) or {}
        email = str(body.get("email") or email or "").strip()
        if not email:
            return jsonify({"ok": False, "error": "email_required"}), 400
        out = license_api_post("/api/paypal/create-order", {"email": email})
        save_shared_license_file(key, email)
        return jsonify({"ok": True, **out})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/license/activate")
@app.post("/water/license/activate")
def api_activate_license():
    try:
        if not LICENSE_SERVER_URL:
            return jsonify({"ok": False, "error": "license_server_url_not_configured"}), 400
        key0, email0 = load_shared_license_file()
        body = request.get_json(silent=True) or {}
        key = str(body.get("license_key") or key0 or "").strip().upper()
        email = str(body.get("email") or email0 or "").strip()
        if not key:
            return jsonify({"ok": False, "error": "license_key_required"}), 400
        out = license_api_post("/api/license/activate", {
            "license_key": key,
            "instance_fingerprint": instance_fingerprint(),
        })
        if not out.get("licensed"):
            return jsonify({"ok": False, "error": out.get("error") or "license_not_activated", "raw": out}), 400
        save_shared_license_file(key, email)
        refresh_license_state()
        return jsonify({"ok": True, "license": state.get("license")})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/license/release")
@app.post("/water/license/release")
def api_release_license():
    try:
        if not LICENSE_SERVER_URL:
            return jsonify({"ok": False, "error": "license_server_url_not_configured"}), 400
        key, email = load_shared_license_file()
        body = request.get_json(silent=True) or {}
        key = str(body.get("license_key") or key or "").strip().upper()
        if not key:
            return jsonify({"ok": False, "error": "license_key_required"}), 400
        license_api_post("/api/license/release", {
            "license_key": key,
            "instance_fingerprint": instance_fingerprint(),
        })
        save_shared_license_file("", email)
        refresh_license_state()
        return jsonify({"ok": True, "license": state.get("license")})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/license/start-trial-ui")
@app.post("/water/license/start-trial-ui")
def ui_start_trial():
    key, email = load_shared_license_file()
    email = str(request.form.get("email") or email or "").strip()
    save_shared_license_file(key, email)
    refresh_license_state()
    return redirect(request.referrer or "..")


@app.post("/license/create-order-ui")
@app.post("/water/license/create-order-ui")
def ui_create_order():
    try:
        key, email = load_shared_license_file()
        email = str(request.form.get("email") or email or "").strip()
        if not email:
            return redirect(request.referrer or "..")
        out = license_api_post("/api/paypal/create-order", {"email": email})
        save_shared_license_file(key, email)
        if out.get("approve_url"):
            return redirect(out.get("approve_url"))
    except Exception:
        pass
    return redirect(request.referrer or "..")


@app.post("/license/activate-ui")
@app.post("/water/license/activate-ui")
def ui_activate_license():
    key0, email0 = load_shared_license_file()
    key = str(request.form.get("license_key") or key0 or "").strip().upper()
    email = str(request.form.get("email") or email0 or "").strip()
    if key:
        try:
            out = license_api_post("/api/license/activate", {
                "license_key": key,
                "instance_fingerprint": instance_fingerprint(),
            })
            if out.get("licensed"):
                save_shared_license_file(key, email)
                refresh_license_state()
                state["last_error"] = None
            else:
                state["last_error"] = out.get("error") or "license_not_activated"
        except Exception as e:
            state["last_error"] = f"license_activate_error: {e}"
    else:
        state["last_error"] = "license_key_required"
    return redirect(request.referrer or "..")


@app.post("/license/release-ui")
@app.post("/water/license/release-ui")
def ui_release_license():
    key0, email0 = load_shared_license_file()
    key = str(request.form.get("license_key") or key0 or "").strip().upper()
    if key:
        try:
            license_api_post("/api/license/release", {
                "license_key": key,
                "instance_fingerprint": instance_fingerprint(),
            })
            save_shared_license_file("", email0)
            refresh_license_state()
        except Exception:
            pass
    return redirect(request.referrer or "..")


@app.get("/health")
@app.get("/water/health")
def health():
    return jsonify({
        "ok": True,
        "ontec_ok": state["ok"],
        "last_error": state["last_error"],
        "last_poll": state["last_poll"],
        "base_url": BASE_URL,
        "meter": METER,
        "interval_seconds": INTERVAL,
        "currency": CURRENCY,
        "license": state["license"],
    })


@app.get("/")
@app.get("/water")
def home():
    l = state.get("license", {})
    lic = "Licensed" if l.get("licensed") else ("Trial" if l.get("trialActive") else f"Locked ({l.get('reason')})")
    trial_days_left = "-"
    if l.get("trialActive") and l.get("expiresAt"):
        try:
            exp = datetime.fromisoformat(str(l.get("expiresAt")).replace("Z", "+00:00"))
            now = datetime.now(exp.tzinfo) if exp.tzinfo else datetime.now()
            days = (exp - now).total_seconds() / 86400.0
            trial_days_left = str(max(0, int(days) + (1 if days % 1 > 0 else 0)))
        except Exception:
            trial_days_left = "-"
    rows = "".join([f"<li><code>{e['entity_id']}</code> — {e['description']}</li>" for e in SENSOR_CATALOG])
    cfg = "".join([f"<li><code>{c['key']}</code> — {c['description']}</li>" for c in CONFIG_CATALOG])
    key, email = load_shared_license_file()
    return f"""
    <html><body style='font-family:Arial,sans-serif;padding:20px'>
      <h2>Iteology Ontec Water Meter</h2>
      <p><b>Base URL:</b> {BASE_URL}</p>
      <p><b>Meter:</b> {METER}</p>
      <p><b>Interval:</b> {INTERVAL}s</p>
      <p><b>Currency:</b> {CURRENCY}</p>
      <p><b>License:</b> {lic}</p>
      <p><b>Trial policy:</b> 7-day trial, then annual license required.</p>
      <p><b>Trial days left:</b> {trial_days_left}</p>
      <p><b>Last poll:</b> {state.get('last_poll')}</p>
      <p><b>Status:</b> {'OK' if state.get('ok') else 'ERROR'}</p>
      <p><b>Last error:</b> {state.get('last_error') or '-'}</p>

      <h3>License</h3>
      <p>This Ontec add-on has its own independent licensing UI and flow.</p>
      <p>License keys are cross-compatible across Iteology add-ons (e.g. Ontec and WhatsApp), but activation/release is handled here in this Ontec add-on.</p>
      <form method='POST' action='./license/start-trial-ui' style='margin-bottom:8px'>
        <input name='email' placeholder='Email' value='{email or ""}' style='padding:6px;min-width:280px'/>
        <button type='submit'>Start/Refresh Trial</button>
      </form>
      <form method='POST' action='./license/activate-ui' style='margin-bottom:8px'>
        <input name='email' placeholder='Email' value='{email or ""}' style='padding:6px;min-width:280px'/>
        <input name='license_key' placeholder='License key' value='{key or ""}' style='padding:6px;min-width:280px'/>
        <button type='submit'>Activate License</button>
      </form>
      <form method='POST' action='./license/release-ui' style='margin-bottom:8px'>
        <input name='license_key' placeholder='License key' value='{key or ""}' style='padding:6px;min-width:280px'/>
        <button type='submit'>Release License</button>
      </form>
      <form method='POST' action='./license/create-order-ui'>
        <input name='email' placeholder='Email' value='{email or ""}' style='padding:6px;min-width:280px'/>
        <button type='submit'>Buy Annual License</button>
      </form>

      <h3>Sensors and binary sensors</h3>
      <ul>{rows}</ul>
      <h3>Config inputs</h3>
      <ul>{cfg}</ul>
      <p><a href='./sensors'>JSON sensor catalog</a> | <a href='./config-help'>JSON config help</a> | <a href='./health'>Health</a></p>
    </body></html>
    """


if __name__ == "__main__":
    t = threading.Thread(target=poll_loop, daemon=True)
    t.start()
    app.run(host="0.0.0.0", port=8099)




