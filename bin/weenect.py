#!/usr/bin/env python3
"""
Weenect -> LoxBerry/Loxone Bridge  (v0.2)

Modi:
  weenect.py daemon                        Pollt die Weenect-Cloud, publiziert per MQTT, hoert auf MQTT-Befehle
  weenect.py cmd <tracker> <befehl> [wert] Einzelbefehl (wird von cmd.php aufgerufen)
  weenect.py list                          Tracker als JSON (Webinterface)
  weenect.py diag                          API-Diagnose (Webinterface)

Befehle:
  interval <wert>   0/aus = Eco Plus (GPS aus), 1 = Smart (1 min), 5 = Eco (5 min),
                    30s = Active, 10s = Active Plus, oder Modusname (smart, eco, eco_plus ...)
  flash [min]       Licht blinkend 1/2/5/10/30 min, 0 = aus
  light [min]       Licht dauerhaft, 0 = aus
  ring [s] | vibrate [n] | refresh | superlive [min] | raw <json>

APIs:
  v5  https://api.weenect.com/v5  (aktuelle Web-App: /auth/login, /user/tracker/{id}/light|mode|ring ...)
  v4  https://apiv4.weenect.com/v4 (hass-weenect/aioweenect: /mytracker) -> Telemetrie + Fallback
"""
import json
import logging
import logging.handlers
import math
import os
import re
import sys
import threading
import time

import requests

PLUGIN = "weenect"
LBHOME = os.environ.get("LBHOMEDIR", "/opt/loxberry")
CFGDIR = os.environ.get("LBPCONFIG", LBHOME + "/config/plugins") + "/" + PLUGIN
DATADIR = os.environ.get("LBPDATA", LBHOME + "/data/plugins") + "/" + PLUGIN
LOGDIR = os.environ.get("LBPLOG", LBHOME + "/log/plugins") + "/" + PLUGIN
GENERAL_JSON = os.environ.get("LBSCONFIG", LBHOME + "/config/system") + "/general.json"

CFGFILE = CFGDIR + "/weenect.json"
TOKENFILE = DATADIR + "/token.json"
V5FILE = DATADIR + "/v5.json"
STATEFILE = DATADIR + "/state.json"
POKEFILE = DATADIR + "/refresh.flag"
CONTROLFILE = DATADIR + "/control.json"     # von Loxone gesteuert: Freigabe Automatik + Basis-Modus
NEARFILE = DATADIR + "/nearmode.json"        # vom Daemon geschrieben: Zonennaehe-Zustand

API4 = os.environ.get("WEENECT_API4", "https://apiv4.weenect.com/v4/")
API5 = os.environ.get("WEENECT_API5", "https://api.weenect.com/v5/")
HEADERS4 = {
    "User-Agent": "LoxBerry-Weenect/0.2",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://my.weenect.com",
    "x-app-version": "0.1.0", "x-app-user-id": "", "x-app-type": "userspace",
}
HEADERS5 = {
    "User-Agent": "LoxBerry-Weenect/0.2",
    "Accept": "application/json",
    "Content-Type": "application/json",
    "Origin": "https://my.weenect.com",
}

# Trackermodi der neuen API (my.weenect.com, Stand Dez 2026) -> GPS-Intervall in Minuten
MODES = {"active_plus": 0.17, "active": 0.5, "smart": 1, "eco": 5, "eco_plus": 0}
VALUE_TO_MODE = {"0": "eco_plus", "AUS": "eco_plus", "OFF": "eco_plus",
                 "1": "smart", "1M": "smart", "5": "eco", "5M": "eco",
                 "30S": "active", "0.5": "active", "10S": "active_plus"}
V4_FALLBACK = {"smart": "1M", "eco": "5M", "active": "30S"}
LIGHT_DURATIONS = [1, 2, 5, 10, 30]

DEFAULTS = {
    "username": "", "password": "",
    "poll_seconds": 60, "topic": "weenect",
    "home_lat": "", "home_lon": "",
    "loglevel": "INFO",
    "alarm_zone": "",          # Name der Zone, bei deren Betreten geblinkt wird (leer = aus)
    "alarm_flash_min": 5,      # Blinkdauer je Ausloesung (1/2/5/10/30)
    "alarm_retrigger": True,   # erneut ausloesen, solange er in der Zone ist
    "alarm_exit_stop": True,   # Licht beim Verlassen ausschalten
    "alarm_max_min": 30,       # max. Blinkzeit pro Aufenthalt in der Zone (0 = unbegrenzt)
    "alarm_prewarn_m": 30,     # Vorwarnung: schon bei diesem Abstand zur Zone ausloesen (0 = erst in der Zone)
    "near_mode": "",           # Modus in Zonennaehe: "" = aus, "active" (30 s) oder "active_plus" (10 s)
    "near_m": 60,              # Abstand zur Zone, ab dem near_mode gilt
    "mqtt_host": "", "mqtt_port": "", "mqtt_user": "", "mqtt_pass": "",
}

log = logging.getLogger(PLUGIN)


# --------------------------------------------------------------------------- helpers
def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, data):
    try:
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception as e:
        log.debug("save %s: %s", path, e)


def load_cfg():
    cfg = dict(DEFAULTS)
    cfg.update(load_json(CFGFILE, {}))
    return cfg


def setup_logging(cfg, to_stderr=False):
    os.makedirs(LOGDIR, exist_ok=True)
    os.makedirs(DATADIR, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(LOGDIR + "/weenect.log", maxBytes=512_000, backupCount=2)
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
    log.addHandler(h)
    if to_stderr:
        log.addHandler(logging.StreamHandler(sys.stderr))
    log.setLevel(getattr(logging, str(cfg.get("loglevel", "INFO")).upper(), logging.INFO))


def slug(name):
    s = str(name).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "tracker"


def haversine_m(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000.0 * math.asin(math.sqrt(a))


def iso_to_epoch(s):
    if not s:
        return 0
    try:
        from datetime import datetime
        return int(datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp())
    except Exception:
        return 0


def normalize_mode(value):
    v = str(value).strip()
    if v.lower() in MODES:
        return v.lower()
    key = v.upper().replace(" ", "")
    if key in VALUE_TO_MODE:
        return VALUE_TO_MODE[key]
    if re.fullmatch(r"\d+(\.0+)?", v) and str(int(float(v))) in VALUE_TO_MODE:
        return VALUE_TO_MODE[str(int(float(v)))]
    raise ValueError("Ungueltiges Intervall '%s' (erlaubt: 0, 1, 5, 30s, 10s oder %s)" % (value, ", ".join(MODES)))


def light_minutes(value, default=1):
    if value in (None, ""):
        return default
    n = int(float(value))
    if n <= 0:
        return 0
    return min(LIGHT_DURATIONS, key=lambda d: abs(d - n))   # auf erlaubte Stufe runden


def find_key(obj, names, depth=0):
    """Ersten Wert zu einem der Schluessel in verschachteltem JSON finden (v5-Schema nicht dokumentiert)."""
    if depth > 4:
        return None
    if isinstance(obj, dict):
        for n in names:
            if n in obj and obj[n] not in (None, ""):
                return obj[n]
        for v in obj.values():
            r = find_key(v, names, depth + 1)
            if r is not None:
                return r
    elif isinstance(obj, list) and obj:
        return find_key(obj[0], names, depth + 1)
    return None



# --------------------------------------------------------------------------- Zonen
def _pt(p):
    """Punkt aus dict oder Liste -> (a, b, is_geojson_order_unknown)"""
    if isinstance(p, dict):
        lat = p.get("latitude", p.get("lat"))
        lon = p.get("longitude", p.get("lng", p.get("lon")))
        if lat is not None and lon is not None:
            return (float(lat), float(lon)), False
        return None, False
    if isinstance(p, (list, tuple)) and len(p) >= 2:
        return (float(p[0]), float(p[1])), True
    return None, False


def _find_points(z):
    for k in ("points", "polygon", "coordinates", "vertices", "path", "polygon_points", "shape", "geometry", "area"):
        v = z.get(k)
        if isinstance(v, str):
            try:
                v = json.loads(v)
            except ValueError:
                continue
        if isinstance(v, dict):                       # GeoJSON geometry
            if v.get("coordinates"):
                c = v["coordinates"]
                while isinstance(c, list) and c and isinstance(c[0], list) and isinstance(c[0][0], list):
                    c = c[0]
                return c, "geojson"
            v = v.get("points") or v.get("coordinates")
        if isinstance(v, list) and len(v) >= 3:
            while isinstance(v[0], list) and v[0] and isinstance(v[0][0], list):
                v = v[0]
            return v, "list"
    return None, None


def parse_zones(raw, ref=None):
    """raw: Antwort von /geofences bzw. /zones. ref: (lat, lon) zur Bestimmung der Koordinatenreihenfolge."""
    items = raw.get("items", raw.get("data", raw.get("geofences", raw))) if isinstance(raw, dict) else raw
    zones = []
    for z in items or []:
        if not isinstance(z, dict):
            continue
        name = z.get("name") or z.get("label") or str(z.get("id"))
        zone = {"id": z.get("id"), "name": name, "slug": slug(name),
                "type": z.get("zone_type") or "",
                "active": z.get("active", z.get("is_active", True)) is not False}
        # v5-Format: {"shape": {"type": "polygon", "vertices": [...]}} bzw. {"type": "circle", "coordinates": {...}}
        sh = z.get("shape") if isinstance(z.get("shape"), dict) else None
        if sh:
            if isinstance(sh.get("vertices"), list) and len(sh["vertices"]) >= 3:
                poly = [xy for xy, _ in (_pt(p) for p in sh["vertices"]) if xy]
                if len(poly) >= 3:
                    zone.update(shape="polygon", points=poly)
                    zones.append(zone)
                    continue
            c = sh.get("coordinates") if isinstance(sh.get("coordinates"), dict) else sh
            r = c.get("distance", c.get("radius", sh.get("radius")))
            if c.get("latitude") is not None and r:
                zone.update(shape="circle", lat=float(c["latitude"]), lon=float(c["longitude"]), radius=float(r))
                zones.append(zone)
                continue
        pts, kind = _find_points(z)
        if pts:
            poly = []
            ambiguous = False
            for p in pts:
                xy, amb = _pt(p)
                if xy:
                    poly.append(xy)
                    ambiguous = ambiguous or amb
            if kind == "geojson":
                poly = [(b, a) for a, b in poly]       # GeoJSON = [lon, lat]
            elif ambiguous and ref and poly:
                d1 = haversine_m(ref[0], ref[1], poly[0][0], poly[0][1])
                d2 = haversine_m(ref[0], ref[1], poly[0][1], poly[0][0])
                if d2 < d1:
                    poly = [(b, a) for a, b in poly]
            if len(poly) >= 3:
                zone.update(shape="polygon", points=poly)
                zones.append(zone)
                continue
        lat, lon = z.get("latitude"), z.get("longitude")
        r = z.get("distance", z.get("radius"))
        if lat is not None and lon is not None and r:
            zone.update(shape="circle", lat=float(lat), lon=float(lon), radius=float(r))
            zones.append(zone)
            continue
        zone.update(shape="unknown", keys=sorted(z.keys()))
        zones.append(zone)
    return zones


def point_in_zone(lat, lon, zone):
    if zone.get("shape") == "circle":
        return haversine_m(lat, lon, zone["lat"], zone["lon"]) <= zone["radius"]
    if zone.get("shape") == "polygon":
        inside = False
        pts = zone["points"]
        j = len(pts) - 1
        for i in range(len(pts)):
            yi, xi = pts[i]
            yj, xj = pts[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
                inside = not inside
            j = i
        return inside
    return False


def zone_distance_m(lat, lon, zone):
    """Abstand in Metern zum Zonenrand (0 = in der Zone)."""
    if zone.get("shape") == "circle":
        return max(0.0, haversine_m(lat, lon, zone["lat"], zone["lon"]) - zone["radius"])
    if zone.get("shape") != "polygon":
        return None
    if point_in_zone(lat, lon, zone):
        return 0.0
    # lokale ebene Projektion in Metern (genau genug fuer einige hundert Meter)
    ky = 111320.0
    kx = 111320.0 * math.cos(math.radians(lat))
    pts = [((b - lon) * kx, (a - lat) * ky) for a, b in zone["points"]]
    best = None
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        t = 0.0 if l2 == 0 else max(0.0, min(1.0, -(x1 * dx + y1 * dy) / l2))
        d = math.hypot(x1 + t * dx, y1 + t * dy)
        best = d if best is None else min(best, d)
    return best


def zone_selected(cfg, z):
    az = (cfg.get("alarm_zone") or "").strip()
    if not az:
        return False
    return z.get("type") == "danger" if az == "*" else slug(az) == z["slug"]

# --------------------------------------------------------------------------- API
class ApiError(RuntimeError):
    def __init__(self, status, text):
        super().__init__("HTTP %s: %s" % (status, text[:300]))
        self.status = status


class Weenect:
    def __init__(self, cfg):
        self.cfg = cfg
        self.s = requests.Session()
        self.lock = threading.RLock()
        self.tok4 = load_json(TOKENFILE, {}).get("token")
        self.v5 = load_json(V5FILE, {})          # tokens + erkannte Varianten

    # ---------------- v4
    def _login4(self):
        r = self.s.post(API4 + "user/login", headers=HEADERS4, timeout=15,
                        json={"username": self.cfg["username"], "password": self.cfg["password"]})
        if r.status_code != 200:
            raise ApiError(r.status_code, "v4-Login: " + r.text)
        self.tok4 = "JWT " + r.json()["access_token"]
        save_json(TOKENFILE, {"token": self.tok4, "ts": int(time.time())})

    def v4(self, method, uri, body=None, retry=True):
        with self.lock:
            if not self.tok4:
                self._login4()
            r = self.s.request(method, API4 + uri.lstrip("/"), json=body, timeout=15,
                               headers=dict(HEADERS4, Authorization=self.tok4))
            if r.status_code == 401 and retry:
                self.tok4 = None
                return self.v4(method, uri, body, False)
        return self._result(r)

    # ---------------- v5
    def _save5(self):
        save_json(V5FILE, self.v5)

    def _login5(self):
        u, p = self.cfg["username"], self.cfg["password"]
        variants = [self.v5.get("login_field")] if self.v5.get("login_field") else ["email", "username"]
        last = None
        for field in variants:
            r = self.s.post(API5 + "auth/login", headers=HEADERS5, timeout=15, json={field: u, "password": p})
            if r.status_code // 100 == 2:
                self._store_tokens(r.json())
                self.v5["login_field"] = field
                self._save5()
                log.info("v5-Login erfolgreich")
                return
            last = r
        raise ApiError(last.status_code, "v5-Login: " + last.text)

    def _store_tokens(self, d):
        d = d.get("data", d) if isinstance(d, dict) else {}
        self.v5["access"] = d.get("access_token") or d.get("token")
        self.v5["refresh"] = d.get("refresh_token") or self.v5.get("refresh")
        exp = d.get("expires_at")
        if isinstance(exp, str):
            exp = iso_to_epoch(exp)
        if not exp and d.get("expires_in"):
            exp = time.time() + float(d["expires_in"])
        self.v5["exp"] = float(exp or time.time() + 600)
        if self.v5["exp"] > 1e12:          # ms
            self.v5["exp"] /= 1000

    def _ensure5(self):
        if self.v5.get("access") and time.time() < self.v5.get("exp", 0) - 30:
            return
        if self.v5.get("refresh"):
            r = self.s.post(API5 + "auth/refresh", headers=HEADERS5, timeout=15,
                            json={"refresh_token": self.v5["refresh"]})
            if r.status_code // 100 == 2:
                self._store_tokens(r.json())
                self._save5()
                return
        self._login5()

    def v5req(self, method, uri, body=None, retry=True):
        with self.lock:
            self._ensure5()
            r = self.s.request(method, API5 + uri.lstrip("/"), json=body, timeout=15,
                               headers=dict(HEADERS5, Authorization="Bearer " + self.v5["access"]))
            if r.status_code == 401 and retry:
                self.v5["access"] = None
                return self.v5req(method, uri, body, False)
        return self._result(r)

    @staticmethod
    def _result(r):
        if r.status_code // 100 != 2:
            raise ApiError(r.status_code, r.text)
        if r.status_code == 204 or not r.content:
            return None
        try:
            return r.json()
        except ValueError:
            return {"message": r.text}

    # ---------------- high level
    def trackers(self):
        """Telemetrie: v4 /mytracker (bewaehrtes Schema), sonst v5 /user/trackers."""
        try:
            items = (self.v4("GET", "mytracker") or {}).get("items", [])
            return [("v4", t) for t in items]
        except Exception as e:
            log.debug("v4 /mytracker nicht verfuegbar: %s", e)
        d = self.v5req("GET", "user/trackers")
        items = d.get("items", d.get("data", d)) if isinstance(d, dict) else d
        return [("v5", t) for t in (items or [])]

    def zones(self, tid, ref=None):
        """Zonen des Trackers, 10 min gecacht. v5 /geofences, sonst v4 /zones."""
        c = getattr(self, "_zcache", {}).get(tid)
        if c and time.time() - c[0] < 600:
            return c[1]
        raw = None
        try:
            raw = self.v5req("GET", "user/tracker/%s/geofences" % tid)
        except Exception as e:
            log.debug("v5 geofences: %s", e)
        zones = parse_zones(raw, ref) if raw else []
        if not zones:
            try:
                zones = parse_zones(self.v4("GET", "mytracker/%s/zones" % tid), ref)
            except Exception as e:
                log.debug("v4 zones: %s", e)
        if not hasattr(self, "_zcache"):
            self._zcache = {}
        self._zcache[tid] = (time.time(), zones)
        return zones

    def get_mode(self, tid):
        c = getattr(self, "_mcache", {}).get(tid)
        if c and time.time() - c[0] < 300:
            return c[1]
        m = self._get_mode(tid)
        if not hasattr(self, "_mcache"):
            self._mcache = {}
        self._mcache[tid] = (time.time(), m)
        return m

    def invalidate(self):
        self._mcache = {}

    def _get_mode(self, tid):
        try:
            d = self.v5req("GET", "user/tracker/%s/mode" % tid)
            name = find_key(d, ["name", "mode"]) if isinstance(d, dict) else d
            return str(name).lower() if name else None
        except Exception as e:
            log.debug("Modus lesen: %s", e)
            return None

    def set_mode(self, tid, mode):
        """Body/Methode fuer /mode ist nicht dokumentiert -> Varianten probieren, funktionierende merken."""
        known = self.v5.get("mode_variant")
        variants = [known] if known else []
        variants += [v for v in (["PUT", "name"], ["PUT", "mode"], ["POST", "name"], ["POST", "mode"],
                                 ["PATCH", "name"], ["PATCH", "mode"]) if v != known]
        errors = []
        for method, field in variants:
            try:
                self.v5req(method, "user/tracker/%s/mode" % tid, {field: mode})
                now = self._get_mode(tid)
                if now and now != mode:
                    errors.append("%s {%s} -> akzeptiert, Modus aber %s" % (method, field, now))
                    continue
                if known != [method, field]:
                    self.v5["mode_variant"] = [method, field]
                    self._save5()
                    log.info("Modus-Variante erkannt: %s {%s}", method, field)
                return "v5"
            except ApiError as e:
                errors.append("%s {%s} -> %s" % (method, field, e.status))
                if e.status in (401, 403):
                    break
        if mode in V4_FALLBACK:
            try:
                self.v4("POST", "mytracker/%s/mode" % tid, {"mode": V4_FALLBACK[mode]})
                log.warning("Modus ueber v4 gesetzt (%s); v5: %s", V4_FALLBACK[mode], "; ".join(errors))
                return "v4"
            except Exception as e:
                errors.append("v4 -> %s" % e)
        raise RuntimeError("Modus setzen fehlgeschlagen: " + "; ".join(errors))


# --------------------------------------------------------------------------- state
def tracker_state(src, t, api, cfg):
    if src == "v4":
        pos = (t.get("position") or [{}])[0] or {}
        last = pos.get("last_message") or pos.get("date_server")
    else:
        pos = t.get("last_position") or t.get("position") or t.get("lastPosition") or {}
        if isinstance(pos, list):
            pos = pos[0] if pos else {}
        last = find_key(pos, ["server_date", "date_server", "last_message"]) or find_key(t, ["server_date", "last_message"])
    tid = t.get("id")
    mode = api.get_mode(tid) if tid is not None else None
    st = {
        "id": tid,
        "name": t.get("name"),
        "battery": pos.get("battery") if pos.get("battery") is not None else find_key(t, ["battery"]),
        "online": 1 if (pos.get("is_online") if "is_online" in pos else find_key(t, ["is_online", "online"])) else 0,
        "valid_signal": 1 if pos.get("valid_signal") else 0,
        "latitude": pos.get("latitude"),
        "longitude": pos.get("longitude"),
        "accuracy_m": pos.get("radius"),
        "speed": pos.get("speed"),
        "gsm": pos.get("gsm"),
        "satellites": pos.get("satellites"),
        "zone": pos.get("geofence_name") or "",
        "last_message": last or "",
        "last_message_epoch": iso_to_epoch(last),
        "mode": mode or "",
        "interval_min": MODES.get(mode, -1) if mode else -1,
        "freq_mode": t.get("freq_mode") or "",
        "remaining_days": t.get("remaining_days"),
        "api": src,
    }
    st["age_s"] = int(time.time()) - st["last_message_epoch"] if st["last_message_epoch"] else -1
    st["position_epoch"] = iso_to_epoch(pos.get("tracker_date") or pos.get("date_tracker")) or st["last_message_epoch"]
    # Zonen: eigene Geometrie-Pruefung + Zonenname aus der Position
    st["zones"] = {}
    st["danger_zones"] = []
    if tid is not None and st["latitude"] is not None:
        try:
            ref = (float(st["latitude"]), float(st["longitude"]))
            for z in api.zones(tid, ref):
                inside = point_in_zone(ref[0], ref[1], z) if z.get("active") else False
                if st["zone"] and slug(st["zone"]) == z["slug"]:
                    inside = True
                st["zones"][z["slug"]] = 1 if inside else 0
                if z.get("type") == "danger":
                    st["danger_zones"].append(z["slug"])
                if z.get("active") and zone_selected(cfg, z):
                    d = 0.0 if inside else zone_distance_m(ref[0], ref[1], z)
                    if d is not None:
                        prev = st.get("dist_alarm_m")
                        st["dist_alarm_m"] = round(d) if prev is None else min(prev, round(d))
        except Exception as e:
            log.debug("Zonenpruefung: %s", e)
    try:
        hl, ho = float(cfg.get("home_lat")), float(cfg.get("home_lon"))
        if st["latitude"] is not None:
            st["distance_home_m"] = round(haversine_m(hl, ho, float(st["latitude"]), float(st["longitude"])))
    except (TypeError, ValueError):
        pass
    return st


# --------------------------------------------------------------------------- Steuerung
def load_control():
    c = load_json(CONTROLFILE, {})
    c.setdefault("armed", True)
    c.setdefault("base", {})
    return c


def save_control(c):
    save_json(CONTROLFILE, c)


# --------------------------------------------------------------------------- commands
def find_tracker(api, key):
    trackers = api.trackers()
    key = str(key).strip().lower()
    for _, t in trackers:
        if key in (str(t.get("id")), slug(t.get("name", ""))):
            return t
    if len(trackers) == 1 and key in ("", "default", "1"):
        return trackers[0][1]
    raise ValueError("Tracker '%s' nicht gefunden. Vorhanden: %s" %
                     (key, ", ".join("%s (%s)" % (slug(t.get("name", "")), t.get("id")) for _, t in trackers)))


def v5_or_v4(api, path5, body5, path4):
    try:
        api.v5req("POST", path5, body5)
    except Exception as e:
        if not path4:
            raise
        log.debug("v5 %s fehlgeschlagen (%s), versuche v4", path5, e)
        api.v4("POST", path4)


def run_command(api, cfg, tracker_key, cmd, value=None, source="ext"):
    """source='ext': Befehl von Loxone/Webinterface/MQTT; 'auto': von der Alarmzonen-Automatik."""
    cmd = cmd.lower()
    if cmd == "alarm":
        on = str(value).strip().lower() in ("1", "on", "ein", "true")
        ctl = load_control()
        ctl["armed"] = on
        save_control(ctl)
        res = "Alarmzonen-Automatik %s" % ("freigegeben" if on else "gesperrt")
        log.info(res)
        try:
            open(POKEFILE, "w").close()
        except Exception:
            pass
        return res
    t = find_tracker(api, tracker_key)
    tid = t["id"]
    key = slug(t.get("name") or str(tid))
    base = "user/tracker/%s/" % tid
    if cmd == "interval":
        mode = normalize_mode(value)
        if source == "ext":
            ctl = load_control()
            ctl["base"][key] = mode
            save_control(ctl)
            near = load_json(NEARFILE, {}).get(key, {}).get("near")
            if near and ctl.get("armed", True) and mode != "eco_plus":
                res = "Modus %s gemerkt - wird nach Verlassen der Zonennaehe gesetzt" % mode
                log.info("[%s] %s", t.get("name"), res)
                return res
        via = api.set_mode(tid, mode)
        res = "Modus -> %s (%s min) [%s]" % (mode, MODES[mode], via)
    elif cmd in ("flash", "light"):
        n = light_minutes(value)
        if n == 0:
            api.v5req("POST", base + "light/stop")
            res = "Licht aus"
        else:
            api.v5req("POST", base + "light", {"duration": n, "mode": "wink" if cmd == "flash" else "continuous"})
            res = "Licht %s %d min" % ("blinkend" if cmd == "flash" else "dauerhaft", n)
    elif cmd == "ring":
        n = int(float(value)) if value not in (None, "", "1") else 10
        if n <= 0:
            api.v5req("POST", base + "ring/stop")
            res = "Klingeln gestoppt"
        else:
            v5_or_v4(api, base + "ring", {"duration": n}, "mytracker/%s/ring" % tid)
            res = "Klingeln gesendet"
    elif cmd == "vibrate":
        n = int(float(value)) if value not in (None, "") else 3
        v5_or_v4(api, base + "vibrate", {"vibration_duration": 1, "vibration_count": max(1, n)},
                 "mytracker/%s/vibrate" % tid)
        res = "Vibration gesendet"
    elif cmd == "refresh":
        v5_or_v4(api, base + "refresh", None, "mytracker/%s/position/refresh" % tid)
        res = "Positionsabfrage angefordert"
    elif cmd == "superlive":
        n = int(float(value)) if value not in (None, "", "1") else 5
        if n <= 0:
            api.v5req("POST", base + "superlive/stop")
            res = "Super-Live gestoppt"
        else:
            v5_or_v4(api, base + "superlive", {"duration": n * 60}, "mytracker/%s/st-mode" % tid)
            res = "Super-Live %d min" % n
    elif cmd == "raw":
        # {"api":"v5","method":"GET","path":"user/tracker/{id}/mode","body":null}
        spec = json.loads(value)
        fn = api.v5req if spec.get("api", "v5") == "v5" else api.v4
        out = fn(spec.get("method", "GET"), spec["path"].replace("{id}", str(tid)), spec.get("body"))
        res = json.dumps(out)[:1500]
    else:
        raise ValueError("Unbekannter Befehl: %s" % cmd)
    log.info("[%s] %s", t.get("name"), res)
    api.invalidate()
    try:
        open(POKEFILE, "w").close()
    except Exception:
        pass
    return res


def diag(api):
    out = {}
    try:
        api.v4("GET", "mytracker")
        out["v4_mytracker"] = "ok"
    except Exception as e:
        out["v4_mytracker"] = str(e)[:200]
    try:
        d = api.v5req("GET", "user/trackers")
        out["v5_trackers"] = json.dumps(d)[:1500]
        items = d.get("items", d.get("data", d)) if isinstance(d, dict) else d
        if items:
            tid = items[0].get("id")
            for p in ("user/tracker/%s/mode" % tid, "user/modes", "user/tracker/%s/geofences" % tid):
                try:
                    out[p] = json.dumps(api.v5req("GET", p))[:800]
                except Exception as e:
                    out[p] = str(e)[:200]
            p = "user/tracker/%s/geofences" % tid
            if out.get(p, "").startswith("HTTP"):           # Pfad gibt es nicht -> v4-Zonen zeigen
                try:
                    out["v4_zones"] = json.dumps(api.v4("GET", "mytracker/%s/zones" % tid))[:800]
                except Exception as e:
                    out["v4_zones"] = str(e)[:200]
            out["zonen_erkannt"] = [
                dict({k: v for k, v in z.items() if k != "points"}, punkte=len(z.get("points", [])))
                for z in api.zones(tid)]
    except Exception as e:
        out["v5_trackers"] = str(e)[:300]
    out["v5_login_field"] = api.v5.get("login_field")
    out["v5_mode_variant"] = api.v5.get("mode_variant")
    return out


# --------------------------------------------------------------------------- MQTT
def mqtt_settings(cfg):
    g = load_json(GENERAL_JSON, {})
    m = {k.lower(): v for k, v in (g.get("Mqtt") or g.get("mqtt") or {}).items()}
    return {
        "host": cfg.get("mqtt_host") or m.get("brokerhost") or "localhost",
        "port": int(cfg.get("mqtt_port") or m.get("brokerport") or 1883),
        "user": cfg.get("mqtt_user") or m.get("brokeruser") or "",
        "pass": cfg.get("mqtt_pass") or m.get("brokerpass") or "",
    }


def make_mqtt(cfg, on_command):
    import paho.mqtt.client as mqtt
    ms = mqtt_settings(cfg)
    if hasattr(mqtt, "CallbackAPIVersion"):
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="loxberry-weenect")
    else:
        c = mqtt.Client(client_id="loxberry-weenect")
    if ms["user"]:
        c.username_pw_set(ms["user"], ms["pass"])
    base = cfg["topic"].rstrip("/")
    c.will_set(base + "/bridge/online", "0", retain=True)

    def on_connect(client, *args):
        client.subscribe(base + "/+/cmd/#")
        client.publish(base + "/bridge/online", "1", retain=True)
        log.info("MQTT verbunden mit %s:%s", ms["host"], ms["port"])

    def on_message(client, userdata, msg):
        parts = msg.topic[len(base) + 1:].split("/")
        if len(parts) >= 3 and parts[1] == "cmd":
            on_command(parts[0], parts[2], msg.payload.decode(errors="ignore").strip())

    c.on_connect = on_connect
    c.on_message = on_message
    c.reconnect_delay_set(1, 60)
    c.connect_async(ms["host"], ms["port"], 60)
    c.loop_start()
    return c



class AlarmZone:
    """Blinken beim Betreten der Alarmzone, nachtriggern solange drinnen, Licht aus beim Verlassen."""
    def __init__(self, api, cfg, report):
        self.api, self.cfg, self.report = api, cfg, report
        self.state = {}          # tracker -> {"inside":0/1, "until":ts, "pos":ts}

    def _do(self, trk, minutes):
        def work():
            try:
                res = run_command(self.api, self.cfg, trk, "flash", str(minutes), source="auto")
                self.report(trk, "Alarmzone: " + res)
            except Exception as e:
                log.error("Alarmzone-Aktion fehlgeschlagen: %s", e)
                self.report(trk, "FEHLER Alarmzone: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    def triggered(self, trk, st, inside):
        """In der Zone ODER naeher als alarm_prewarn_m (abzgl. GPS-Ungenauigkeit). Hysterese 15 m."""
        if inside:
            return 1
        pre = float(self.cfg.get("alarm_prewarn_m") or 0)
        d = st.get("dist_alarm_m")
        if pre <= 0 or d is None:
            return 0
        acc = float(st.get("accuracy_m") or 0)
        eff = max(0.0, d - min(acc, 30))
        was = self.state.get(trk, {}).get("inside")
        return 1 if eff <= (pre + 15 if was else pre) else 0

    def _chunk(self, s):
        """Naechste Blinkdauer unter Beruecksichtigung des Limits pro Aufenthalt (0 = keins mehr)."""
        want = light_minutes(self.cfg.get("alarm_flash_min") or 5)
        limit = int(self.cfg.get("alarm_max_min") or 0)
        if limit <= 0:
            return want
        rest = limit - s["used"]
        if rest <= 0:
            return 0
        fits = [d for d in LIGHT_DURATIONS if d <= min(want, rest)]
        return fits[-1] if fits else 0

    def disarm(self, trk):
        """Automatik gesperrt: laufendes Alarm-Blinken beenden, Zustand zuruecksetzen."""
        s = self.state.pop(trk, None)
        if s and s.get("until", 0) > time.time():
            log.info("[%s] Automatik gesperrt -> Licht aus", trk)
            self._do(trk, 0)

    def check(self, trk, st, inside):
        s = self.state.setdefault(trk, {"inside": 0, "until": 0, "used": 0, "capped": False})
        now = time.time()
        if s["inside"] is None:                     # Start des Daemons: nur Zustand merken
            s["inside"] = inside
            return
        if inside and not s["inside"]:
            s["used"], s["capped"] = 0, False          # neuer Aufenthalt
            # nur auf frische Positionen reagieren (max. 5 min alt)
            if st.get("age_s", -1) < 0 or st["age_s"] <= 300:
                m = self._chunk(s)
                if m:
                    log.info("[%s] betritt Alarmzone '%s' -> blinken %d min", trk,
                             self.cfg["alarm_zone"].replace("*", "Gefahrenzone"), m)
                    self._do(trk, m)
                    s["until"], s["used"] = now + m * 60, s["used"] + m
        elif inside and s["inside"] and self.cfg.get("alarm_retrigger", True) and now > s["until"] - 10:
            m = self._chunk(s)
            if m:
                log.info("[%s] noch in Alarmzone -> erneut blinken %d min (gesamt %d min)", trk, m, s["used"] + m)
                self._do(trk, m)
                s["until"], s["used"] = now + m * 60, s["used"] + m
            elif not s["capped"]:
                s["capped"] = True
                log.info("[%s] Blink-Limit %s min erreicht - Pause bis zum naechsten Betreten", trk, self.cfg.get("alarm_max_min"))
                self.report(trk, "Alarmzone: Blink-Limit erreicht")
        elif not inside and s["inside"]:
            log.info("[%s] hat Alarmzone verlassen", trk)
            if self.cfg.get("alarm_exit_stop", True) and now < s["until"]:
                self._do(trk, 0)
            s["until"] = 0
        s["inside"] = inside


class NearMode:
    """In Zonennaehe schnelleren Trackermodus setzen, danach vorherigen Modus wiederherstellen."""
    def __init__(self, api, cfg, report):
        self.api, self.cfg, self.report = api, cfg, report
        self.file = NEARFILE
        self.state = load_json(self.file, {})      # trk -> {"near": bool, "prev": mode}

    def is_near(self, trk):
        return self.state.get(trk, {}).get("near", False)

    def _set(self, trk, mode, why):
        def work():
            try:
                res = run_command(self.api, self.cfg, trk, "interval", mode, source="auto")
                self.report(trk, "%s: %s" % (why, res))
            except Exception as e:
                log.error("Naehe-Modus fehlgeschlagen: %s", e)
                self.report(trk, "FEHLER Naehe-Modus: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    def check(self, trk, st):
        target = (self.cfg.get("near_mode") or "").strip().lower()
        d = st.get("dist_alarm_m")
        if target not in MODES or d is None:
            return
        lim = float(self.cfg.get("near_m") or 60)
        s = self.state.setdefault(trk, {"near": False, "prev": None})
        if not s["near"] and d <= lim:
            cur = load_control()["base"].get(trk) or st.get("mode") or "smart"
            s["near"] = True
            if cur != target:
                s["prev"] = cur
                log.info("[%s] %d m zur Zone -> Modus %s (vorher %s)", trk, d, target, cur)
                self._set(trk, target, "Zonennaehe")
            save_json(self.file, self.state)
        elif s["near"] and d > lim + 20:
            self._leave(trk, s, "%d m zur Zone" % d)

    def _leave(self, trk, s, why):
        s["near"] = False
        back = load_control()["base"].get(trk) or s.get("prev")
        if back and back != (self.cfg.get("near_mode") or "").lower():
            log.info("[%s] %s -> zurueck auf %s", trk, why, back)
            self._set(trk, back, "Zonennaehe verlassen")
        s["prev"] = None
        save_json(self.file, self.state)

    def disarm(self, trk):
        s = self.state.get(trk)
        if s and s.get("near"):
            self._leave(trk, s, "Automatik gesperrt")

# --------------------------------------------------------------------------- daemon
def daemon():
    cfg = load_cfg()
    setup_logging(cfg)
    log.info("Weenect-Daemon v0.2 startet (Poll %ss, Topic %s)", cfg["poll_seconds"], cfg["topic"])
    if not cfg["username"] or not cfg["password"]:
        log.error("Keine Zugangsdaten konfiguriert - Daemon wartet")
    api = Weenect(cfg)
    base = cfg["topic"].rstrip("/")
    last = {}

    def on_command(tracker, cmd, value):
        def work():
            try:
                res = run_command(api, cfg, tracker, cmd, value)
                client.publish("%s/%s/last_command" % (base, tracker), res)
            except Exception as e:
                log.error("Befehl %s/%s fehlgeschlagen: %s", tracker, cmd, e)
                client.publish("%s/%s/last_command" % (base, tracker), "FEHLER: %s" % e)
        threading.Thread(target=work, daemon=True).start()

    client = make_mqtt(cfg, on_command)
    report = lambda trk, txt: client.publish("%s/%s/last_command" % (base, trk), txt)
    alarm = AlarmZone(api, cfg, report)
    near = NearMode(api, cfg, report)
    fast = False
    poll = max(15, int(cfg.get("poll_seconds") or 60))
    errors = 0
    full_every = 600
    last_full = 0
    while True:
        if cfg["username"] and cfg["password"]:
            try:
                states = {}
                fast = False
                full = time.time() - last_full > full_every
                for src, t in api.trackers():
                    st = tracker_state(src, t, api, cfg)
                    key = slug(st["name"] or str(st["id"]))
                    states[key] = st
                    pub = {k: v for k, v in st.items() if k not in ("zones", "danger_zones")}
                    for zs, inside in st["zones"].items():
                        pub["zone_" + zs] = inside
                    pub["zones"] = ",".join(st["zones"].keys())
                    az = (cfg.get("alarm_zone") or "").strip()
                    if az:
                        if az == "*":     # alle Gefahrenzonen (zone_type = danger)
                            dz = st.get("danger_zones", [])
                            pub["alarm_zone"] = 1 if any(st["zones"].get(z) for z in dz) else 0
                        else:
                            pub["alarm_zone"] = st["zones"].get(slug(az), 0)
                        armed = load_control().get("armed", True)
                        pub["alarm_armed"] = 1 if armed else 0
                        if armed:
                            trig = alarm.triggered(key, st, pub["alarm_zone"])
                            alarm.check(key, st, trig)
                            near.check(key, st)
                            fast = fast or near.is_near(key)
                        else:
                            trig = 0
                            alarm.disarm(key)
                            near.disarm(key)
                        pub["alarm_active"] = trig
                    for k, v in pub.items():
                        if v is None:
                            continue
                        topic = "%s/%s/%s" % (base, key, k)
                        if full or last.get(topic) != v:
                            client.publish(topic, str(v), retain=True)
                            last[topic] = v
                if full:
                    last_full = time.time()
                save_json(STATEFILE, {"ts": int(time.time()), "trackers": states})
                client.publish(base + "/bridge/api_ok", "1", retain=True)
                errors = 0
            except Exception as e:
                errors += 1
                log.error("Abfrage fehlgeschlagen (%d): %s", errors, e)
                client.publish(base + "/bridge/api_ok", "0", retain=True)
        wait = poll if errors == 0 else min(600, poll * errors)
        if fast and errors == 0:
            wait = min(wait, 10)          # in Zonennaehe schneller abfragen
        for _ in range(wait):
            if os.path.exists(POKEFILE):
                time.sleep(3)
                try:
                    os.remove(POKEFILE)
                except OSError:
                    pass
                break
            time.sleep(1)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    mode = sys.argv[1]
    if mode == "daemon":
        daemon()
        return
    cfg = load_cfg()
    setup_logging(cfg)
    api = Weenect(cfg)
    try:
        if mode == "list":
            out = []
            for src, t in api.trackers():
                st = tracker_state(src, t, api, cfg)
                st["slug"] = slug(t.get("name", ""))
                out.append(st)
            print(json.dumps({"ok": True, "trackers": out}))
        elif mode == "diag":
            print(json.dumps({"ok": True, "diag": diag(api)}, indent=1))
        elif mode == "cmd" and len(sys.argv) >= 4:
            res = run_command(api, cfg, sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
            print(json.dumps({"ok": True, "result": res}))
        else:
            print(__doc__)
            sys.exit(1)
    except Exception as e:
        log.error("%s: %s", mode, e)
        print(json.dumps({"ok": False, "error": str(e)}))
        sys.exit(2)


if __name__ == "__main__":
    main()
