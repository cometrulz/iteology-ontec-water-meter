import os
import time
import json
import hashlib
import threading
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify

app = Flask(__name__)

BASE_URL = os.getenv("ONTEC_BASE_URL", "https://home.ontec.co.za/EnergyInsight").rstrip("/")
USERNAME = os.getenv("ONTEC_USERNAME", "")
PASSWORD = os.getenv("ONTEC_PASSWORD", "")
METER = str(os.getenv("ONTEC_METER", "77584664"))
INTERVAL = int(os.getenv("ONTEC_INTERVAL_SECONDS", "120"))
TIMEOUT = int(os.getenv("ONTEC_TIMEOUT_SECONDS", "30"))
VERIFY_SSL = os.getenv("ONTEC_VERIFY_SSL", "true").lower() == "true"

LICENSE_SERVER_URL = os.getenv("ONTEC_LICENSE_SERVER_URL", "https://walicense.webeology.app").rstrip("/")
LICENSE_EMAIL = os.getenv("ONTEC_LICENSE_EMAIL", "")
LICENSE_KEY = os.getenv("ONTEC_LICENSE_KEY", "")

SUPERVISOR_TOKEN = os.getenv("SUPERVISOR_TOKEN", "")
CORE_API = "http://supervisor/core/api"

AUTH_DIR = "/config/baileys_auth"
SHARED_LICENSE_FILE = f"{AUTH_DIR}/license.json"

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
                "updated_at": datetime.utcnow().isoformat() + "Z",
            }, f, indent=2)
    except Exception:
        pass


def instance_fingerprint():
    raw = f"{METER}|{BASE_URL}|iteology-ontec-water-meter"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def license_api_post(route, payload):
    url = f"{LICENSE_SERVER_URL}{route}"
    r = requests.post(url, json=payload, timeout=20)
    r.raise_for_status()
    return r.json()


def refresh_license_state():
    key, email = load_shared_license_file()
    state["license"]["lastCheckedAt"] = datetime.utcnow().isoformat() + "Z"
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

    # no valid key yet -> try trial linked to same account email if provided
    if email:
        try:
            out = license_api_post("/api/trial/start", {
                "instance_fingerprint": fp,
                "email": email,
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


def publish(today, yday, d7, d30):
    units = (today.get("units") or "L").upper()

    def put(eid, val, name, unit=None, extra=None):
        attrs = {"friendly_name": name}
        if unit:
            attrs["unit_of_measurement"] = unit
        if extra:
            attrs.update(extra)
        ha_set_state(eid, val, attrs)

    put("sensor.ontec_usage_today", today.get("usageTotal", 0), "Ontec Usage Today", units)
    put("sensor.ontec_usage_yesterday", yday.get("usageTotal", 0), "Ontec Usage Yesterday", units)
    put("sensor.ontec_usage_last_7_days", d7.get("usageTotal", 0), "Ontec Usage Last 7 Days", units)
    put("sensor.ontec_usage_last_30_days", d30.get("usageTotal", 0), "Ontec Usage Last 30 Days", units)
    put("sensor.ontec_mtd_usage_total", today.get("mtdUsageTotal", 0), "Ontec MTD Usage Total", units)
    put("sensor.ontec_units", units, "Ontec Units")

    mtd = float(today.get("mtdUsageTotal", 0) or 0)
    put("sensor.ontec_mtd_daily_average", round(mtd / max(datetime.now().day, 1), 2), "Ontec MTD Daily Average", units)

    leak = bool(today.get("leakDetected", False))
    ha_set_state("binary_sensor.ontec_leak_detected", "on" if leak else "off", {
        "friendly_name": "Ontec Leak Detected",
        "device_class": "problem"
    })

    now_iso = datetime.now().isoformat()
    put("sensor.ontec_poll_time", now_iso, "Ontec Poll Time")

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


@app.get("/health")
def health():
    return jsonify({
        "ok": True,
        "ontec_ok": state["ok"],
        "last_error": state["last_error"],
        "last_poll": state["last_poll"],
        "base_url": BASE_URL,
        "meter": METER,
        "interval_seconds": INTERVAL,
        "license": state["license"],
    })


@app.get("/")
def home():
    l = state.get("license", {})
    lic = "Licensed" if l.get("licensed") else ("Trial" if l.get("trialActive") else f"Locked ({l.get('reason')})")
    return f"""
    <html><body style='font-family:Arial,sans-serif;padding:20px'>
      <h2>Iteology Ontec Water Meter</h2>
      <p><b>Base URL:</b> {BASE_URL}</p>
      <p><b>Meter:</b> {METER}</p>
      <p><b>Interval:</b> {INTERVAL}s</p>
      <p><b>License:</b> {lic}</p>
      <p><b>Last poll:</b> {state.get('last_poll')}</p>
      <p><b>Status:</b> {'OK' if state.get('ok') else 'ERROR'}</p>
      <p><b>Last error:</b> {state.get('last_error') or '-'}</p>
    </body></html>
    """


if __name__ == "__main__":
    t = threading.Thread(target=poll_loop, daemon=True)
    t.start()
    app.run(host="0.0.0.0", port=8099)
