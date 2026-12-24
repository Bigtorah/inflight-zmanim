#!/usr/bin/env python3
"""
In-flight zmanim sheet maker.

Give it a flight number and a date. It finds recent real flight paths for that
flight (and, if needed, other flights on the same route) in adsb.lol's free
daily archives, works out the zmanim for the ground directly under the plane,
and makes a printable PDF laid out by takeoff time.

Example:
    python make_sheet.py --flight LY118 --date 2026-12-26
"""
import argparse, bisect, csv, datetime as dt, gzip, html, io, json, math, os, re
import statistics, subprocess, sys, tarfile, tempfile, urllib.request
from collections import Counter, defaultdict
from zoneinfo import ZoneInfo

import ephem
from timezonefinder import TimezoneFinder

UTC = dt.timezone.utc
ARCHIVE_URL = ("https://github.com/adsblol/globe_history_{y}/releases/download/"
               "v{d}-planes-readsb-prod-0/v{d}-planes-readsb-prod-0.tar.{part}")
AIRPORTS_URL = "https://raw.githubusercontent.com/davidmegginson/ourairports-data/main/airports.csv"

# Common airline codes: what's printed on the ticket -> the radio callsign prefix.
IATA_TO_ICAO = {
    "LY": "ELY", "6H": "ISR", "IZ": "AIZ", "DL": "DAL", "UA": "UAL", "AA": "AAL",
    "B6": "JBU", "NK": "NKS", "F9": "FFT", "WN": "SWA", "AS": "ASA", "BA": "BAW",
    "VS": "VIR", "LH": "DLH", "LX": "SWR", "OS": "AUA", "AF": "AFR", "KL": "KLM",
    "AZ": "ITY", "IB": "IBE", "TP": "TAP", "LO": "LOT", "SN": "BEL", "TK": "THY",
    "EK": "UAE", "EY": "ETD", "QR": "QTR", "AC": "ACA", "WS": "WJA", "AM": "AMX",
    "CM": "CMP", "AV": "AVA", "LA": "LAN", "W6": "WZZ", "FR": "RYR", "U2": "EZY",
    "A3": "AEE", "SK": "SAS", "AY": "FIN", "EI": "EIN", "ET": "ETH", "MS": "MSR",
    "SQ": "SIA", "CX": "CPA", "QF": "QFA", "NH": "ANA", "JL": "JAL", "KE": "KAL",
    "HU": "CHH", "CA": "CCA", "AI": "AIC", "PD": "POE", "G4": "AAY", "HA": "HAL",
}

# ---------------------------------------------------------------- zmanim
# kind: "after"  = may only act after it  -> margin pushes the late end later
#       "before" = a deadline             -> margin pushes the early end earlier
#       "both"   = used both ways          -> margin on both ends
ZMANIM = [
    ("alos",          "Dawn (Alos)",           "עלות השחר",            "16.1°",                        "after"),
    ("misheyakir",    "Earliest Talis",        "זמן ציצית ותפילין",     "11.5°",                        "after"),
    ("netz",          "Sunrise (Netz)",        "הנץ החמה",             "בגובה פני הים",                "both"),
    ("shema_mga",     "Latest Shema MGA",      "סוף זמן קריאת שמע",     "מגן אברהם, 72 דקות",          "before"),
    ("shema_gra",     "Latest Shema Gra",      "סוף זמן קריאת שמע",     'גר"א',                         "before"),
    ("tefila_gra",    "Latest Shachris",       "סוף זמן תפילה",         'גר"א',                         "before"),
    ("chatzos",       "Midday (Chatzos)",      "חצות היום",            "",                             "both"),
    ("mincha_gedola", "Earliest Mincha",       "מנחה גדולה",           'גר"א, 6.5 שעות זמניות',        "after"),
    ("plag",          "Plag HaMincha",         "פלג המנחה",            'גר"א',                         "both"),
    ("shkia",         "Sunset (Shkia)",        "שקיעת החמה",           "בגובה פני הים",                "both"),
    ("tzeis",         "Nightfall (Tzeis)",     "צאת הכוכבים",          "42 דקות אחרי השקיעה",         "after"),
    ("chatzos_layla", "Midnight",              "חצות הלילה",           "",                             "both"),
]
KEYS = [z[0] for z in ZMANIM]
SUN = ephem.Sun()


def _event(obs, fn, horizon, center):
    obs.horizon = horizon
    try:
        return getattr(obs, fn)(SUN, use_center=center).datetime().replace(tzinfo=UTC)
    except (ephem.AlwaysUpError, ephem.NeverUpError):
        return None


_day_cache = {}


def day_zmanim(lat, lon, dayno):
    """Zmanim for the local (mean-solar) day number `dayno` at lat/lon. Times are UTC."""
    key = (round(lat, 1), round(lon, 1), dayno)
    if key in _day_cache:
        return _day_cache[key]
    lat, lon = key[0], key[1]
    midnight = dt.datetime(1970, 1, 1, tzinfo=UTC) + dt.timedelta(days=dayno) - dt.timedelta(hours=lon / 15)
    o = ephem.Observer(); o.lat = str(lat); o.lon = str(lon); o.pressure = 0
    o.date = midnight.replace(tzinfo=None)
    rise = _event(o, "next_rising", "-0:50", False)
    sset = _event(o, "next_setting", "-0:50", False)
    alos = _event(o, "next_rising", "-16.1", True)
    mis = _event(o, "next_rising", "-11.5", True)
    z = dict.fromkeys(KEYS)
    z["alos"], z["misheyakir"], z["netz"], z["shkia"] = alos, mis, rise, sset
    if rise and sset and sset > rise:
        sz = (sset - rise) / 12
        a72, t72 = rise - dt.timedelta(minutes=72), sset + dt.timedelta(minutes=72)
        z["shema_mga"] = a72 + 3 * (t72 - a72) / 12
        z["shema_gra"] = rise + 3 * sz
        z["tefila_gra"] = rise + 4 * sz
        z["chatzos"] = rise + 6 * sz
        z["mincha_gedola"] = rise + 6.5 * sz
        z["plag"] = sset - 1.25 * sz
        z["tzeis"] = sset + dt.timedelta(minutes=42)
    # Midnight: halfway between this day's sunset and the next sunrise.
    if sset:
        o.date = sset.replace(tzinfo=None)
        nxt = _event(o, "next_rising", "-0:50", False)
        if nxt:
            z["chatzos_layla"] = sset + (nxt - sset) / 2
    _day_cache[key] = z
    return z


def zman_at(key, lat, lon, t):
    """The zman `key` for the local day the point (lat, lon) is in at moment t."""
    shift = dt.timedelta(hours=lon / 15)
    if key == "chatzos_layla":   # nights run from local noon to local noon
        shift -= dt.timedelta(hours=12)
    dayno = math.floor(((t + shift) - dt.datetime(1970, 1, 1, tzinfo=UTC)).total_seconds() / 86400)
    return day_zmanim(lat, lon, dayno)[key]


# ---------------------------------------------------------------- geometry
def dist_km(a, b, c, d):
    a, b, c, d = map(math.radians, (a, b, c, d))
    h = math.sin((c - a) / 2) ** 2 + math.cos(a) * math.cos(c) * math.sin((d - b) / 2) ** 2
    return 6371 * 2 * math.asin(min(1, math.sqrt(h)))


def gc_point(p, q, f):
    la1, lo1, la2, lo2 = map(math.radians, (p[0], p[1], q[0], q[1]))
    d = 2 * math.asin(min(1, math.sqrt(math.sin((la2 - la1) / 2) ** 2 +
                                       math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)))
    if d < 1e-9:
        return p
    A, B = math.sin((1 - f) * d) / math.sin(d), math.sin(f * d) / math.sin(d)
    x = A * math.cos(la1) * math.cos(lo1) + B * math.cos(la2) * math.cos(lo2)
    y = A * math.cos(la1) * math.sin(lo1) + B * math.cos(la2) * math.sin(lo2)
    z = A * math.sin(la1) + B * math.sin(la2)
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


# ---------------------------------------------------------------- airports
class Airports:
    def __init__(self, cache_dir):
        path = os.path.join(cache_dir, "airports.csv")
        if not os.path.exists(path):
            log("Downloading the airport list ...")
            urllib.request.urlretrieve(AIRPORTS_URL, path)
        self.rows, self.by_icao = [], {}
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["type"] in ("large_airport", "medium_airport") and r["iata_code"]:
                    row = (r["iata_code"], r["name"], r["municipality"], r["iso_country"],
                           float(r["latitude_deg"]), float(r["longitude_deg"]), r["type"])
                    self.rows.append(row)
                    self.by_icao[r["ident"]] = row
        self.by_iata = {r[0]: r for r in self.rows}

    def nearest(self, lat, lon, within_km=30):
        best = None
        for r in self.rows:
            if abs(r[4] - lat) > 1 or abs(r[5] - lon) > 1.5:
                continue
            d = dist_km(lat, lon, r[4], r[5])
            if d <= within_km and (best is None or d < best[0]):
                best = (d, r)
        return best[1] if best else None

    def city_near(self, lat, lon, within_km=250):
        best = None
        for r in self.rows:
            if r[6] != "large_airport" or abs(r[4] - lat) > 3 or abs(r[5] - lon) > 4:
                continue
            d = dist_km(lat, lon, r[4], r[5])
            if d <= within_km and (best is None or d < best[0]):
                best = (d, r)
        return best


# ---------------------------------------------------------------- data download
def log(*a):
    print(*a, file=sys.stderr, flush=True)


class PartsStream(io.RawIOBase):
    """Reads the numbered .tar.aa, .tar.ab, ... files of one day as one stream."""
    def __init__(self, day):
        self.day, self.parts, self.cur = day, iter("abcdefghij"), None
        self._next()

    def _next(self):
        for p in self.parts:
            url = ARCHIVE_URL.format(y=self.day.year, d=self.day.strftime("%Y.%m.%d"), part="a" + p)
            try:
                self.cur = urllib.request.urlopen(url, timeout=60)
                return
            except Exception:
                break
        self.cur = None

    def readable(self):
        return True

    def readinto(self, b):
        while self.cur is not None:
            n = self.cur.readinto(b)
            if n:
                return n
            self._next()
        return 0


def lat_lon_pattern(lat, lon, dlat=0.4, dlon=0.6):
    def prefixes(v, d):
        out = set()
        x = v - d
        while x <= v + d + 1e-9:
            out.add(re.escape(f"{x:.1f}"))
            x += 0.1
        return "|".join(sorted(out))
    return re.compile((r",(?:%s)\d*,(?:%s)\d*," % (prefixes(lat, dlat), prefixes(lon, dlon))).encode())


def parse_trace(raw):
    j = json.loads(raw)
    t0, pts, cs = j["timestamp"], [], ""
    for r in j["trace"]:
        if len(r) > 8 and isinstance(r[8], dict) and r[8].get("flight"):
            cs = r[8]["flight"].strip()
        alt = r[3]
        alt = -1 if alt == "ground" else (alt if isinstance(alt, (int, float)) else None)
        pts.append((t0 + r[0], r[1], r[2], alt, cs))
    return j["icao"], pts


def scan_day(day, cs_re, route_res, keep_fn, cache_dir=None):
    """Stream one day's archive; return {icao: points} for traces worth keeping."""
    import hashlib, pickle
    ck = None
    if cache_dir:
        sig = cs_re.pattern + b"|" + (route_res[0].pattern + route_res[1].pattern if route_res else b"")
        ck = os.path.join(cache_dir, f"day-{day}-{hashlib.md5(sig).hexdigest()[:10]}.pkl")
        if os.path.exists(ck):
            with open(ck, "rb") as f:
                kept = pickle.load(f)
            log(f"  {day}: {len(kept)} aircraft (saved from an earlier run)")
            return kept, True
    kept, n = {}, 0
    try:
        tf = tarfile.open(fileobj=io.BufferedReader(PartsStream(day), 1 << 20), mode="r|")
        for m in tf:
            if not (m.isfile() and "/traces/" in m.name and "trace_full_" in m.name):
                continue
            raw = tf.extractfile(m).read()
            n += 1
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass
            hit_cs = bool(cs_re.search(raw))
            hit_route = bool(route_res) and bool(route_res[0].search(raw) or route_res[1].search(raw))
            if not (hit_cs or hit_route):
                continue
            icao, pts = parse_trace(raw)
            if hit_cs or keep_fn(pts):
                kept[icao] = pts
    except Exception as e:  # a missing or partial day is not fatal
        log(f"  {day}: {e}")
    log(f"  {day}: read {n} aircraft, kept {len(kept)}")
    if ck and n > 0:
        with open(ck, "wb") as f:
            pickle.dump(kept, f)
    return kept, n > 0


# ---------------------------------------------------------------- flights from tracks
def clean_positions(run):
    """Drop impossible positions. Near Israel and other places GPS is often jammed or
    spoofed, so a plane can suddenly 'jump' hundreds of km or sit frozen while descending."""
    out = []
    for p in run:
        if out:
            q = out[-1]
            secs = max(p[0] - q[0], 1)
            if (p[1], p[2]) == (q[1], q[2]) and p[3] is not None and q[3] is not None and abs(p[3] - q[3]) > 300:
                continue                       # frozen position while the altitude changes
            low = p[3] is not None and p[3] < 25000
            vmax = 700 if low else 1250          # km/h
            if (dist_km(q[1], q[2], p[1], p[2]) - 20) / (secs / 3600) > vmax:
                continue                       # a jump no airliner can make
        out.append(p)
    return out


def legs_from_points(pts, airports):
    """Split one aircraft's points into flights (takeoff to landing)."""
    pts = sorted(set(pts), key=lambda p: (p[0], p[1], p[2]))
    legs = []

    def end_airport(p):
        if p[3] is None or p[3] < 6000:
            a = airports.nearest(p[1], p[2], 30)
            if a:
                return a
        near = airports.city_near(p[1], p[2], 250)
        return near[1] if near else None

    def close(run, prev_ground, next_ground):
        run = clean_positions(run)
        if len(run) < 20:
            return
        s, e = run[0], run[-1]
        o, d = end_airport(s), end_airport(e)
        if not o or not d or o[0] == d[0]:
            return
        to = prev_ground if prev_ground and s[0] - prev_ground < 900 else s[0] - (s[3] or 0) / 2200 * 60
        ld = next_ground if next_ground and next_ground - e[0] < 2700 else e[0] + (e[3] or 0) / 2500 * 60
        cs = Counter(p[4] for p in run if p[4]).most_common(1)
        path = [(0.0, o[4], o[5])] + [(p[0] - to, p[1], p[2]) for p in run] + [(ld - to, d[4], d[5])]
        legs.append(dict(origin=o[0], dest=d[0], callsign=cs[0][0] if cs else "",
                         takeoff=to, landing=ld, path=path))

    run, prev_ground = [], None
    for p in pts:
        if p[3] == -1:                         # on the ground (its position may be spoofed; its time isn't)
            if run:
                close(run, prev_ground, p[0]); run = []
            prev_ground = p[0]
            continue
        if run:
            gap = p[0] - run[-1][0]
            low = (run[-1][3] is not None and run[-1][3] < 8000) and (p[3] is not None and p[3] < 8000)
            if gap > 10 * 3600 or (gap > 3 * 3600 and low):
                close(run, prev_ground, None); run = []; prev_ground = None
        run.append(p)
    if run:
        close(run, prev_ground, None)
    return legs


def coverage(path):
    """Share of the flight's minutes that have a real reported position within 5 minutes."""
    ts = [p[0] for p in path[1:-1]]
    dur = path[-1][0] - path[0][0]
    covered = sum(min(b - a, 600) for a, b in zip(ts, ts[1:]) if b - a <= 600)
    return covered / dur if dur else 0


class Path:
    def __init__(self, leg):
        self.leg, self.rel = leg, leg["path"]
        self.ts = [p[0] for p in self.rel]
        self.dur = leg["landing"] - leg["takeoff"]

    def pos(self, s):
        i = bisect.bisect_right(self.ts, s)
        if i <= 0:
            return self.rel[0][1:]
        if i >= len(self.rel):
            return self.rel[-1][1:]
        a, b = self.rel[i - 1], self.rel[i]
        return gc_point(a[1:], b[1:], (s - a[0]) / (b[0] - a[0]))


def events_for(path, takeoff):
    """When each zman happens under the plane, for a flight flying `path` and taking off at `takeoff` (UTC)."""
    out, prev = {}, {}
    s, step = 0, 60
    while s <= path.dur:
        t = takeoff + dt.timedelta(seconds=s)
        lat, lon = path.pos(s)
        for k in KEYS:
            if k in out:
                continue
            z = zman_at(k, lat, lon, t)
            passed = z is not None and z <= t
            if passed and prev.get(k) is False:
                out[k] = (t, lat, lon)
            prev[k] = passed
        s += step
    return out


# ---------------------------------------------------------------- main work
def parse_flight(f):
    f = f.upper().replace(" ", "")
    m = re.fullmatch(r"([A-Z]{3})(\d{1,4})", f)
    if m:
        return m.group(1), int(m.group(2)), f
    m = re.fullmatch(r"([A-Z0-9]{2})(\d{1,4})", f)
    if m and m.group(1) in IATA_TO_ICAO:
        return IATA_TO_ICAO[m.group(1)], int(m.group(2)), f
    sys.exit(f"I don't recognize the flight number '{f}'. Use the form LY118, or the callsign form ELY118.")


ROUTES_URL = "https://raw.githubusercontent.com/vradarserver/standing-data/main/routes/schema-01/{l}/{p}-all.csv"


def lookup_route(prefix, num, airports):
    """Find which airports a flight number flies between, from the free standing-data route list."""
    try:
        with urllib.request.urlopen(ROUTES_URL.format(l=prefix[0], p=prefix), timeout=60) as f:
            for r in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8")):
                if r["Code"] == prefix and r["Number"].lstrip("0") == str(num):
                    stops = r["AirportCodes"].split("-")
                    if len(stops) == 2 and all(x in airports.by_icao for x in stops):
                        return airports.by_icao[stops[0]][0], airports.by_icao[stops[1]][0]
    except Exception as e:
        log(f"Route lookup failed: {e}")
    return None


def scan_days(a):
    """The days of tracks to read: newest first, ending the day before the flight (or yesterday)."""
    latest = min(dt.datetime.now(UTC).date() - dt.timedelta(days=1), a.date - dt.timedelta(days=1))
    return [latest - dt.timedelta(days=i) for i in range(a.days_back + 1)]


def setup_route(a):
    prefix, num, label = parse_flight(a.flight)
    airports = Airports(a.cache)
    if a.from_airport and a.to_airport:
        route = (a.from_airport.upper(), a.to_airport.upper())
        for x in route:
            if x not in airports.by_iata:
                sys.exit(f"Unknown airport code {x}")
    else:
        route = lookup_route(prefix, num, airports)
        if not route:
            sys.exit(f"I couldn't find which airports flight {label} flies between. "
                     "Fill in the departure and arrival airports (for example MIA and TLV) and run it again.")
        log(f"Flight {label} flies {route[0]} -> {route[1]}")
    o, d = airports.by_iata[route[0]], airports.by_iata[route[1]]
    route_res = (lat_lon_pattern(o[4], o[5]), lat_lon_pattern(d[4], d[5]))
    D = dist_km(o[4], o[5], d[4], d[5])

    def keep(pts):
        near_o = any(dist_km(p[1], p[2], o[4], o[5]) < 40 for p in pts[::5])
        near_d = any(dist_km(p[1], p[2], d[4], d[5]) < 40 for p in pts[::5])
        if near_o:
            return any(dist_km(p[1], p[2], d[4], d[5]) < 0.85 * D for p in pts[::20])
        if near_d:
            return any(dist_km(p[1], p[2], o[4], o[5]) < 0.85 * D for p in pts[::20])
        return False

    cs_re = re.compile(rb'"flight":"%s0*%d\s*"' % (prefix.encode(), num))
    cs_match = re.compile(r"%s0*%d$" % (prefix, num))
    return label, route, airports, cs_re, cs_match, route_res, keep


def collect_paths(a):
    """The most recent flights on this route (5 by default), newest first."""
    label, route, airports, cs_re, cs_match, route_res, keep = setup_route(a)
    o, d = airports.by_iata[route[0]], airports.by_iata[route[1]]
    gc_hours = dist_km(o[4], o[5], d[4], d[5]) / 800
    by_icao = defaultdict(list)
    good = []
    for day in scan_days(a):
        log(f"Reading flight tracks for {day} ...")
        kept, _ = scan_day(day, cs_re, route_res, keep, a.cache)
        for icao, pts in kept.items():
            by_icao[icao].extend(pts)
        good, seen = [], set()
        for icao, pts in by_icao.items():
            for l in legs_from_points(pts, airports):
                hrs = (l["landing"] - l["takeoff"]) / 3600
                k = (l["callsign"], round(l["takeoff"] / 3600))
                if (l["origin"], l["dest"]) != route or k in seen or not (0.6 * gc_hours < hrs < 1.8 * gc_hours + 1):
                    continue
                seen.add(k)
                l["mine"] = bool(cs_match.match(l["callsign"]))
                l["coverage"] = coverage(l["path"])
                good.append(l)
        # Stop once there are enough flights (one extra, so a flight split across two days is whole)
        # and this flight number itself has been seen, which gives its usual takeoff time.
        if len(good) > a.max_paths and (any(l["mine"] for l in good) or (a.takeoff_start and a.takeoff_end)):
            break
    good.sort(key=lambda l: -l["takeoff"])
    chosen = good[:a.max_paths]
    if not chosen:
        sys.exit(f"No flights found between {route[0]} and {route[1]} in the last {a.days_back + 1} days of tracks.")
    if len(chosen) < a.max_paths:
        log(f"Note: only {len(chosen)} flights found on this route in the last {a.days_back + 1} days.")
    mine = [l for l in good if l["mine"]]
    if not mine and not (a.takeoff_start and a.takeoff_end):
        sys.exit(f"Flight {label} itself didn't fly in the last {a.days_back + 1} days, so I can't tell its usual takeoff time. "
                 "Run it again and fill in the first and last takeoff times to cover (for example 22:30 and 01:30).")
    return label, route, airports, chosen, mine


def fmt_local(t, tz, with_day=True):
    lt = t.astimezone(tz)
    s = lt.strftime("%-I:%M%p").lower()
    return (lt.strftime("%a") + ": " + s) if with_day else s


def build(a):
    label, route, airports, chosen, mine = collect_paths(a)
    o, d = airports.by_iata[route[0]], airports.by_iata[route[1]]
    tzf = TimezoneFinder()
    tz_o = ZoneInfo(tzf.timezone_at(lat=o[4], lng=o[5]))
    tz_d = ZoneInfo(tzf.timezone_at(lat=d[4], lng=d[5]))
    paths = [Path(l) for l in chosen]

    # Takeoff window (origin local time)
    def at(hhmm, base_date):
        h, m = map(int, hhmm.split(":"))
        return dt.datetime.combine(base_date, dt.time(h, m), tz_o)
    if a.takeoff_start and a.takeoff_end:
        start = at(a.takeoff_start, a.date)
        end = at(a.takeoff_end, a.date)
        if end <= start:
            end += dt.timedelta(days=1)
    else:
        src = mine or chosen
        mins = []
        for l in src:
            lt = dt.datetime.fromtimestamp(l["takeoff"], UTC).astimezone(tz_o)
            mins.append(lt.hour * 60 + lt.minute)
        # keep evening/after-midnight takeoffs together
        ref = statistics.median(mins)
        mins = [m + 1440 if m - ref < -720 else (m - 1440 if m - ref > 720 else m) for m in mins]
        lo, hi = min(mins) - 30, max(mins) + 60
        lo, hi = lo - lo % 10, hi + (-hi) % 10
        if hi - lo < 120:
            hi = lo + 120
        base = dt.datetime.combine(a.date, dt.time(0, 0), tz_o)
        start, end = base + dt.timedelta(minutes=lo), base + dt.timedelta(minutes=hi)
    windows = []
    t = start
    while t < end and len(windows) < 45:
        windows.append(t)
        t += dt.timedelta(minutes=10)

    log(f"Working out zmanim for {len(windows)} takeoff windows x {len(paths)} flight paths ...")
    m = dt.timedelta(minutes=a.margin)
    tiles = []
    for w in windows:
        combos, lands = [], []
        for p in paths:
            for tk in (w, w + dt.timedelta(minutes=10)):
                tk_utc = tk.astimezone(UTC)
                combos.append(events_for(p, tk_utc))
                lands.append(tk_utc + dt.timedelta(seconds=p.dur))
        rows = []
        for key, name, heb, note, kind in ZMANIM:
            ts = [c[key][0] for c in combos if key in c]
            if not ts:
                continue
            lo_t, hi_t = min(ts), max(ts)
            if kind in ("after", "both"):
                hi_t += m
            if kind in ("before", "both"):
                lo_t -= m
            rows.append((name, lo_t, hi_t, len(ts) < len(combos)))
        rows.sort(key=lambda r: r[1])
        tiles.append((w, rows, min(lands), max(lands)))

    # A typical flight, for page 2
    if mine:
        typ_leg = sorted(mine, key=lambda l: l["takeoff"])[len(mine) // 2]
    else:
        typ_leg = chosen[0]
    typ_path = Path(typ_leg)
    tl = dt.datetime.fromtimestamp(typ_leg["takeoff"], UTC).astimezone(tz_o)
    typ_take = dt.datetime.combine(a.date, tl.time(), tz_o)
    if typ_take < start - dt.timedelta(hours=6):
        typ_take += dt.timedelta(days=1)
    typ_ev = events_for(typ_path, typ_take.astimezone(UTC))

    return dict(label=label, route=route, o=o, d=d, tz_o=tz_o, tz_d=tz_d, chosen=chosen, tiles=tiles,
                typ=(typ_take, typ_path, typ_ev), airports=airports, margin=a.margin, date=a.date)


# ---------------------------------------------------------------- PDF
def render(r, out_pdf):
    e = html.escape
    tz_o, tz_d = r["tz_o"], r["tz_d"]
    o, d = r["o"], r["d"]
    city_o = o[2] or o[1]
    off = (dt.datetime.combine(r["date"], dt.time(12), tz_d).utcoffset() -
           dt.datetime.combine(r["date"], dt.time(12), tz_o).utcoffset()).total_seconds() / 3600
    off_s = f"{abs(off):g} hour{'s' if abs(off) != 1 else ''} {'ahead of' if off > 0 else 'behind'}" if off else "the same as"
    dist = dist_km(o[4], o[5], d[4], d[5])
    tile_html = []
    for w, rows, l1, l2 in r["tiles"]:
        w2 = w + dt.timedelta(minutes=10)
        body = "".join(
            f'<tr class="{"maybe" if maybe else ""}"><td>{e(n)}</td><td>{e(rng(lo, hi, tz_o))}</td></tr>'
            for n, lo, hi, maybe in rows)
        body += f'<tr class="land"><td>LANDING</td><td>{e(rng(l1, l2, tz_o))}</td></tr>'
        tile_html.append(
            f'<div class="tile"><div class="th">Use this tile if TAKEOFF was<br>between '
            f'<b>{fmt_local(w, tz_o, False)} and {fmt_local(w2, tz_o, False)}</b><br>'
            f'<i>All times are in {e(city_o)} time</i></div><table>{body}</table></div>')
    pages = []
    for i in range(0, len(tile_html), 15):
        pages.append(f'<div class="grid">{"".join(tile_html[i:i + 15])}</div>')

    typ_take, typ_path, typ_ev = r["typ"]
    typ_rows = []
    for key, name, heb, note, kind in ZMANIM:
        if key not in typ_ev:
            continue
        t, lat, lon = typ_ev[key]
        near = r["airports"].city_near(lat, lon)
        where = (f"near {near[1][2] or near[1][1]}" if near else
                 f"{abs(lat):.0f}°{'N' if lat >= 0 else 'S'}, {abs(lon):.0f}°{'W' if lon < 0 else 'E'}")
        typ_rows.append((t, f"<tr><td>{e(name)}</td><td>{e(fmt_local(t, tz_o))}</td>"
                            f"<td>{e(fmt_local(t, tz_d, False))}</td><td>{e(where)}</td></tr>"))
    typ_rows = "".join(x[1] for x in sorted(typ_rows))
    used = "".join(
        f"<tr><td>{e(l['callsign'] or '?')}</td>"
        f"<td>{e(dt.datetime.fromtimestamp(l['takeoff'], UTC).astimezone(tz_o).strftime('%a %b %-d, ') + dt.datetime.fromtimestamp(l['takeoff'], UTC).astimezone(tz_o).strftime('%-I:%M%p').lower())}</td>"
        f"<td>{(l['landing'] - l['takeoff']) / 3600:.1f} h</td><td>{l['coverage'] * 100:.0f}%</td></tr>"
        for l in r["chosen"])
    defs = "".join(f'<tr><td class="he">{e(h)} <span class="sub">{e(nt)}</span></td><td>{e(n)}</td>'
                   f'<td class="sub">{"later" if k == "after" else ("earlier" if k == "before" else "both ends")}</td></tr>'
                   for _, n, h, nt, k in ZMANIM)
    date_s = r["date"].strftime("%A, %B %-d, %Y")
    H = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@page{{size:letter landscape;margin:0.35in}}
body{{font-family:"DejaVu Sans Condensed","DejaVu Sans","Noto Sans","Noto Sans Hebrew",sans-serif;font-size:7.4pt;color:#111}}
.hdr{{display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:8px}}
.title{{text-align:center;font-size:14pt;line-height:1.25;flex:1}}
.info{{font-size:8pt;line-height:1.35;width:23%}}
.grid{{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;page-break-inside:avoid}}
.grid+.grid{{page-break-before:always;margin-top:0}}
.tile{{border:1px solid #222;border-radius:8px;padding:5px 6px;break-inside:avoid}}
.th{{text-align:center;margin-bottom:4px;line-height:1.3}}
table{{border-collapse:collapse;width:100%}} td{{padding:1.2px 2px;white-space:nowrap}}
.tile td:first-child{{width:40%}}
tr.maybe td{{color:#999}}
tr.land td{{padding-top:4px;font-weight:bold}}
.foot{{margin-top:7px;font-size:7.2pt;color:#333}}
.pb{{page-break-before:always}}
h2{{font-size:12pt;margin:0 0 6px}} .cols{{display:flex;gap:28px}} .cols>div{{flex:1}}
.he{{direction:rtl;text-align:right;font-size:9pt}} .sub{{font-size:7.5pt;color:#555}}
.p2 td{{padding:3px 6px;border-bottom:1px solid #ddd;font-size:8.3pt}} p{{font-size:8.5pt;line-height:1.45;margin:0 0 7px}}
</style></head><body>
<div class="hdr"><div class="info">Flight {e(r['label'])}<br>Departing {e(date_s)}</div>
<div class="title">Zmanim approximations for<br><b>{e(r['route'][0])} → {e(r['route'][1])}</b> flight {e(r['label'])}<br>departing {e(date_s)}</div>
<div class="info">From: ({e(o[0])}) {e(city_o)}<br>To: ({e(d[0])}) {e(d[2] or d[1])}<br>Distance: {dist * 0.621:,.0f} miles / {dist:,.0f} km<br>
<b>All times are in {e(city_o)} time.</b><br>{e(d[2] or d[1])} time is {off_s} {e(city_o)} time.</div></div>
{''.join(pages)}
<div class="foot">Circle the tile that matches your actual TAKEOFF (wheels off the ground), not gate departure. Each zman shows a range: use the end that is stricter for what you are doing.
Gray = may or may not happen during your flight. Ranges include a {r['margin']}-minute safety margin on the strict side. Based on the ground directly under the plane, using the real paths of {len(r['chosen'])} recent flights. Estimates only.</div>
<div class="pb"></div>
<div class="cols"><div>
<h2>Using these zmanim</h2>
<p><b>At takeoff:</b> note the time the plane actually leaves the ground, and use the matching tile. Gate departure and taxi time don't count.</p>
<p><b>Keep your watch on {e(city_o)} time</b> until you land. Every time in this sheet is {e(city_o)} time.</p>
<p><b>Two times per zman:</b> each zman can fall anywhere in its range, depending on the exact takeoff time and the route the plane takes. Use the stricter end: say Shema before the earlier time; don't put on Talis before the later one.</p>
<p><b>Ground, not plane:</b> every zman is for the ground directly below the plane at that moment, not what you see out the window. From the plane the sun appears earlier at Netz and later at Shkia.</p>
<p><b>Safety margin:</b> each range has {r['margin']} minutes added only on its strict side: later for zmanim you may only act after, earlier for deadlines, and both ends for zmanim used both ways.</p>
<p><b>Accuracy:</b> the times come from the real routes of recent flights. Where a path has no reported positions (usually mid-ocean) a straight line is assumed. If your flight takes a very different route, don't rely on these times.</p>
<h2 style="margin-top:12px">A typical flight</h2>
<p>Takeoff {e(fmt_local(typ_take, tz_o))}:</p>
<table class="p2"><tr><td><b>Zman</b></td><td><b>{e(city_o)}</b></td><td><b>{e(d[2] or d[1])}</b></td><td><b>Where (ground below)</b></td></tr>{typ_rows}</table>
</div><div>
<h2>Zmanim included</h2>
<table class="p2"><tr><td></td><td></td><td class="sub">Margin side</td></tr>{defs}</table>
<p style="margin-top:8px">Shaos zmaniyos for the Gra are counted from sunrise to sunset; for the Magen Avraham from 72 minutes before sunrise to 72 minutes after sunset. Each is figured for the location under the plane.</p>
<h2 style="margin-top:10px">Flights the paths came from</h2>
<table class="p2"><tr><td><b>Flight</b></td><td><b>Takeoff ({e(city_o)} time)</b></td><td><b>In the air</b></td><td><b>Reported</b></td></tr>{used}</table>
<p style="margin-top:8px">"Reported" is how much of the flight had real position reports; the rest was filled in with a straight line. Track data from adsb.lol (Open Database License). Airport data from OurAirports.</p>
<p>Prepared {dt.date.today():%B %-d, %Y}. These are estimates. Ask your Rav about any shaila.</p>
</div></div></body></html>"""
    tmp = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8")
    tmp.write(H); tmp.close()
    chrome = next((c for c in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser")
                   if subprocess.run(["which", c], capture_output=True).returncode == 0), None)
    if not chrome:
        html_out = os.path.splitext(out_pdf)[0] + ".html"
        os.replace(tmp.name, html_out)
        log(f"Chrome not found, so I saved the sheet as {html_out} instead.")
        return html_out
    subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={os.path.abspath(out_pdf)}", tmp.name],
                   check=True, capture_output=True)
    os.unlink(tmp.name)
    return out_pdf


def rng(lo, hi, tz):
    a, b = lo.astimezone(tz), hi.astimezone(tz)
    if a.date() == b.date():
        return f"{a:%a}: {a.strftime('%-I:%M%p').lower()} - {b.strftime('%-I:%M%p').lower()}"
    return f"{a:%a} {a.strftime('%-I:%M%p').lower()} - {b:%a} {b.strftime('%-I:%M%p').lower()}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flight", required=True, help="Flight number, e.g. LY118 or DL234")
    ap.add_argument("--date", required=True, type=dt.date.fromisoformat,
                    help="Departure date as on the ticket, YYYY-MM-DD")
    ap.add_argument("--from", dest="from_airport", help="Departure airport code, e.g. MIA (optional)")
    ap.add_argument("--to", dest="to_airport", help="Arrival airport code, e.g. TLV (optional)")
    ap.add_argument("--takeoff-start", help="First takeoff time to cover, HH:MM local (optional)")
    ap.add_argument("--takeoff-end", help="Last takeoff time to cover, HH:MM local (optional)")
    ap.add_argument("--days-back", type=int, default=7, help="How many days of past tracks to search at most")
    ap.add_argument("--plan", action="store_true", help="Only print the route and the days to read")
    ap.add_argument("--scan-day", type=dt.date.fromisoformat, help="Only read this one day of tracks into the cache")
    ap.add_argument("--max-paths", type=int, default=5, help="How many recent flights to use")
    ap.add_argument("--margin", type=int, default=12, help="Safety margin in minutes")
    ap.add_argument("--out", help="Output PDF file")
    ap.add_argument("--cache", default=".cache")
    a = ap.parse_args()
    for v in (a.takeoff_start, a.takeoff_end):
        if v and not re.fullmatch(r"\d{1,2}:\d{2}", v):
            sys.exit("Takeoff times must look like 22:30")
    os.makedirs(a.cache, exist_ok=True)
    if a.plan or a.scan_day:
        label, route, airports, cs_re, cs_match, route_res, keep = setup_route(a)
        if a.plan:
            print(json.dumps({"from": route[0], "to": route[1], "days": [str(x) for x in scan_days(a)]}))
        else:
            scan_day(a.scan_day, cs_re, route_res, keep, a.cache)
        return
    r = build(a)
    out = a.out or os.path.join("sheets", f"{r['label']} {r['route'][0]}-{r['route'][1]} {a.date}.pdf")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    print(render(r, out))


if __name__ == "__main__":
    main()
