#!/usr/bin/env python3
"""Houdt vlucht.json actueel voor vlucht.html (vluchtinfo voor mama).

Draait via .github/workflows/vlucht.yml (elke 5 min op 18-20 dec).
Bronnen:
  1. AeroDataBox via api.market (secret ADB_KEY): verwachte/echte vertrek- en
     aankomsttijden en status. Gratis plan = 400 units, 1 opzoeking = 2 units,
     daarom wordt per vlucht hoogstens om de 15-120 min opgezocht.
  2. airplanes.live / adsb.lol (geen sleutel): live positie van het toestel.
Zonder ADB_KEY blijven de geplande uren staan en komt enkel de positie erbij.
"""
import json, math, os, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "vlucht.json")
UTC = timezone.utc
NOW = datetime.now(UTC)
ADB = "https://prod.api.market/api/v1/aedbx/aerodatabox"
KEY = os.environ.get("ADB_KEY", "").strip()
FORCE = os.environ.get("FORCE") == "1"
SPOEDIG = datetime(2026, 12, 20, 4, 0, tzinfo=UTC)
AIRPORTS = {"HAN": (21.2212, 105.8072), "PEK": (40.0801, 116.5846), "BRU": (50.9014, 4.4844)}


def iso(d):
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if d else None


def parse(s):
    if not s:
        return None
    s = s.strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        d = datetime.fromisoformat(s)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def get(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": "startpagina-vlucht/1.0", **(headers or {})})
    for poging in range(4):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as e:
            if e.code != 429 or poging == 3:
                raise
            time.sleep(5 * (poging + 1))


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def eff(leg, kant):
    """Beste tijd: echt > verwacht > gepland."""
    return parse(leg.get(kant + "Echt")) or parse(leg.get(kant + "Verwacht")) or parse(leg[kant])


def adb(leg):
    dep = parse(leg["vertrek"])
    date = dep.astimezone(timezone(timedelta(hours=leg.get("tzVertrek", 8)))).strftime("%Y-%m-%d")
    url = f"{ADB}/flights/number/{leg['nr']}/{date}?dateLocalRole=Departure&withLocation=true"
    data = get(url, {"x-api-market-key": KEY, "accept": "application/json"})
    if isinstance(data, dict):
        data = data.get("items") or data.get("flights") or [data]
    match = None
    for f in data or []:
        code = ((f.get("departure") or {}).get("airport") or {}).get("iata")
        if code == leg["vanCode"] or match is None:
            match = f
            if code == leg["vanCode"]:
                break
    if not match:
        return False
    d, a = match.get("departure") or {}, match.get("arrival") or {}

    def t(part, *keys):
        for k in keys:
            v = (part.get(k) or {}).get("utc")
            if v:
                return parse(v)
        return None

    dv = t(d, "revisedTime", "predictedTime")
    dr = t(d, "runwayTime") if (match.get("status") not in (None, "Expected", "Unknown", "CheckIn", "Boarding", "GateClosed", "Delayed")) else None
    av = t(a, "revisedTime", "predictedTime")
    ar = t(a, "runwayTime") if match.get("status") == "Arrived" else None
    leg["vertrekVerwacht"] = iso(dv)
    leg["aankomstVerwacht"] = iso(av)
    if dr:
        leg["vertrekEcht"] = iso(dr)
    if ar:
        leg["aankomstEcht"] = iso(ar)
    leg["status"] = match.get("status") or leg.get("status")
    loc = match.get("location") or {}
    if loc.get("lat") is not None:
        leg["positie"] = {
            "lat": loc.get("lat"), "lon": loc.get("lon"),
            "hoogteFt": (loc.get("altitude") or {}).get("feet"),
            "snelheidKmh": (loc.get("groundSpeed") or {}).get("kmPerHour"),
            "tijd": iso(parse(loc.get("reportedAtUtc")) or NOW), "bron": "AeroDataBox"}
    leg["adbCheck"] = iso(NOW)
    return True


def adsb(leg):
    cs = leg["callsign"]
    for url in (f"https://api.airplanes.live/v2/callsign/{cs}", f"https://api.adsb.lol/v2/callsign/{cs}"):
        try:
            ac = (get(url) or {}).get("ac") or []
        except Exception as e:  # noqa: BLE001
            print("positie", url, e)
            continue
        ac = [x for x in ac if x.get("lat") is not None]
        if not ac:
            continue
        x = ac[0]
        seen = NOW - timedelta(seconds=float(x.get("seen_pos") or x.get("seen") or 0))
        alt = x.get("alt_baro")
        leg["positie"] = {
            "lat": x["lat"], "lon": x["lon"],
            "hoogteFt": alt if isinstance(alt, (int, float)) else 0,
            "snelheidKmh": round(float(x.get("gs") or 0) * 1.852),
            "tijd": iso(seen), "bron": url.split("/")[2]}
        return True
    return False


def due(leg, key, minutes):
    last = parse(leg.get(key))
    return FORCE or not last or NOW - last >= timedelta(minutes=minutes)


def main():
    with open(PATH, encoding="utf-8") as fh:
        v = json.load(fh)
    start, end = parse(v["venster"][0]), parse(v["venster"][1])
    if not FORCE and not (start <= NOW <= end):
        print("buiten venster, niets te doen")
        return
    before = json.dumps(v, sort_keys=True)
    fouten = []

    for i, leg in enumerate(v["legs"]):
        dep, arr = eff(leg, "vertrek"), eff(leg, "aankomst")
        done = parse(leg.get("aankomstEcht")) is not None
        if done:
            continue
        # Hoe dicht bij vertrek/landing, hoe vaker opzoeken (spaart API-units).
        near = (dep - timedelta(hours=3) <= NOW <= dep + timedelta(minutes=30)) or (arr - timedelta(hours=2) <= NOW <= arr + timedelta(hours=1))
        flying = dep - timedelta(minutes=20) <= NOW <= arr + timedelta(minutes=45)
        later_leg = i > 0 and NOW < eff(v["legs"][0], "aankomst")
        interval = 15 if near else (120 if later_leg else 60)
        if NOW >= SPOEDIG:  # vanaf 20/12 05:00 Belgische tijd: elke run opzoeken
            interval = 5
        if KEY and due(leg, "adbCheck", interval):
            time.sleep(3)
            try:
                adb(leg)
                print(leg["nr"], "AeroDataBox ok", leg.get("status"))
            except Exception as e:  # noqa: BLE001
                fouten.append(f"{leg['nr']}: {e}")
                print("AeroDataBox fout", leg["nr"], e)
        if flying:
            adsb(leg)
            p = leg.get("positie")
            if p and not leg.get("aankomstVerwacht") and p.get("snelheidKmh"):
                rest = km((p["lat"], p["lon"]), AIRPORTS[leg["naarCode"]])
                eta = parse(p["tijd"]) + timedelta(hours=rest / max(p["snelheidKmh"], 300), minutes=12)
                leg["aankomstSchatting"] = iso(eta)

    v["fout"] = "; ".join(fouten) if fouten else ""
    changed = json.dumps(v, sort_keys=True) != before
    last = parse(v.get("gecontroleerd"))
    if changed or not last or NOW - last >= timedelta(minutes=15) or FORCE:
        v["gecontroleerd"] = iso(NOW)
        with open(PATH, "w", encoding="utf-8") as fh:
            json.dump(v, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("vlucht.json bijgewerkt")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("fout:", e)
        sys.exit(0)
