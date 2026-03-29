import os
import time
import threading
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, request

app = Flask(__name__)

BASE_URL = os.getenv("ONTEC_BASE_URL", "https://home.ontec.co.za/EnergyInsight").rstrip("/")
USERNAME = os.getenv("ONTEC_USERNAME", "")
PASSWORD = os.getenv("ONTEC_PASSWORD", "")
METER = str(os.getenv("ONTEC_METER", "77584664"))
INTERVAL = int(os.getenv("ONTEC_INTERVAL_SECONDS", "120"))
TIMEOUT = int(os.getenv("ONTEC_TIMEOUT_SECONDS", "30"))
VERIFY_SSL = os.getenv("ONTEC_VERIFY_SSL", "true").lower() == "true"
SUPERVISOR_TOKEN = os.getenv("SUPERVISOR_TOKEN", "")

CORE_API = "http://supervisor/core/api"

state = {
    "ok": False,
    "last_error": None,
    "last_poll": None,
    "last_payload": None,
}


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
    })


@app.get("/")
def home():
    return f"""
    <html><body style='font-family:Arial,sans-serif;padding:20px'>
      <h2>Iteology Ontec Water Meter</h2>
      <p><b>Base URL:</b> {BASE_URL}</p>
      <p><b>Meter:</b> {METER}</p>
      <p><b>Interval:</b> {INTERVAL}s</p>
      <p><b>Last poll:</b> {state.get('last_poll')}</p>
      <p><b>Status:</b> {'OK' if state.get('ok') else 'ERROR'}</p>
      <p><b>Last error:</b> {state.get('last_error') or '-'}</p>
      <form method='POST' action='/poll-now'><button type='submit'>Poll now</button></form>
    </body></html>
    """


@app.post("/poll-now")
def poll_now():
    try:
        poll_once()
        return ("ok", 200)
    except Exception as e:
        return (str(e), 500)


if __name__ == "__main__":
    t = threading.Thread(target=poll_loop, daemon=True)
    t.start()
    app.run(host="0.0.0.0", port=8099)
