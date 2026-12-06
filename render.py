"""Kite forecast frame for IJmuiden.

Fetches the wind forecast and draws a 5-day kite dashboard:
  site/kite.png         800x600 landscape (web / iPad)
  site/kite-kindle.png  same image turned for the Kindle's portrait screen

Run:  python render.py            live data
      python render.py --demo     made-up windy week, to check the layout
"""
import json
import math
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- settings
SPOT_NAME = "IJmuiden"
LAT, LON = 52.462, 4.555             # Kennemerstrand, IJmuiden
TZ = "Europe/Amsterdam"

# Wind directions (degrees the wind comes FROM).
GOOD_DIRS = (200, 340)               # SSW .. NNW: side-on to onshore
OK_DIRS = [(170, 200), (340, 370)]   # S and N: side-shore (370 = 10 deg)
# Anything else (NNE .. SSE) is offshore: never kiteable.

# Kite per "effective" wind (knots), twin-tip. First match wins.
# Effective wind = average + GUST_WEIGHT x (gust - average), so a gusty
# 18 kn gusting 27 counts as ~22 kn and gets the 11m, not the 13m.
KITES = [
    (14, 18, "13m", "Duotone Evo D/Lab"),
    (18, 22, "11m", "North Reach Ultra"),
    (22, 26, "9m", "North Orbit"),
    (26, 33, "8m", "North Orbit"),
]
GUST_WEIGHT = 0.4
MIN_KN, MAX_KN = KITES[0][0], KITES[-1][1]   # MIN applies to the average wind
MIN_SESSION_HOURS = 2                # a "go" day needs this many kiteable hours in a row
DAYS_SHOWN = 5

KINDLE_ROTATE = 90                   # degrees; use 270 if the image is upside down in the frame

W, H = 800, 600
SITE = Path(__file__).parent / "site"
FONTS = Path(__file__).parent / "fonts"
BLACK, DARK, MID, LIGHT, FAINT, WHITE = 0, 70, 140, 195, 228, 255


# ---------------------------------------------------------------- data
def fetch_forecast():
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={LAT}&longitude={LON}"
        "&hourly=wind_speed_10m,wind_gusts_10m,wind_direction_10m"
        "&daily=sunrise,sunset,temperature_2m_max,temperature_2m_min"
        "&models=knmi_seamless&wind_speed_unit=kn&cell_selection=sea"
        f"&timezone={TZ.replace('/', '%2F')}&forecast_days=7"
    )
    last_err = None
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # rate limits / network blips: wait and retry
            last_err = e
            time.sleep(20 * (attempt + 1))
    raise SystemExit(f"Could not fetch forecast: {last_err}")


def demo_forecast(now):
    """A made-up week: light, building, strong (9m), side-shore (13m), offshore."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    T, S, G, D = [], [], [], []
    for i in range(24 * 7):
        t = start + timedelta(hours=i)
        x = i / 24
        s = (7 + 3 * math.sin(x * 3) + 15 * math.exp(-((x - 2.45) / 0.55) ** 2)
             + 11.5 * math.exp(-((x - 3.5) / 0.3) ** 2)
             + math.sin(i * 0.37) * 0.8 + math.sin(i * 0.13 + 1) * 0.6)
        d = (200 - 120 * max(0, 1.2 - x) if x < 1.6 else
             230 + (x - 1.6) * 50 if x < 3.0 else 185 if x < 4.0 else 100)
        T.append(t.strftime("%Y-%m-%dT%H:%M"))
        S.append(round(max(s, 2), 1))
        G.append(round(max(s, 2) * 1.28 + 2.5 + abs(math.sin(i * 0.9)) * 1.5, 1))
        D.append(d % 360)
    days = [start + timedelta(days=k) for k in range(7)]
    return {"hourly": {"time": T, "wind_speed_10m": S, "wind_gusts_10m": G,
                       "wind_direction_10m": D},
            "daily": {"time": [d.strftime("%Y-%m-%d") for d in days],
                      "sunrise": [d.strftime("%Y-%m-%dT08:31") for d in days],
                      "sunset": [d.strftime("%Y-%m-%dT16:31") for d in days],
                      "temperature_2m_max": [9, 11, 10, 8, 6, 7, 8],
                      "temperature_2m_min": [4, 7, 8, 5, 2, 1, 3]}}


# ---------------------------------------------------------------- rating
def dir_class(deg):
    if GOOD_DIRS[0] <= deg <= GOOD_DIRS[1]:
        return "good"
    for lo, hi in OK_DIRS:
        if lo <= deg <= hi or lo <= deg + 360 <= hi:
            return "ok"
    return "offshore"


def effective(speed, gust):
    return speed + GUST_WEIGHT * max(gust - speed, 0)


def kite_for(kn):
    for lo, hi, size, _ in KITES:
        if lo <= kn < hi:
            return size
    return None


def kite_name(size):
    return next((name for _, _, sz, name in KITES if sz == size), "")


def build_days(data, now):
    naive_now = now.replace(tzinfo=None)
    h = data["hourly"]
    hours = {}
    for t, s, g, d in zip(h["time"], h["wind_speed_10m"], h["wind_gusts_10m"],
                          h["wind_direction_10m"]):
        if s is not None and d is not None:
            hours[datetime.fromisoformat(t)] = (s, g if g is not None else s, d)

    daily = data["daily"]
    info = {}
    for i, day in enumerate(daily["time"]):
        info[day] = dict(
            rise=datetime.fromisoformat(daily["sunrise"][i]),
            set=datetime.fromisoformat(daily["sunset"][i]),
            tmax=(daily.get("temperature_2m_max") or [None] * 99)[i],
            tmin=(daily.get("temperature_2m_min") or [None] * 99)[i])

    first = naive_now.date()
    if first.isoformat() in info and naive_now > info[first.isoformat()]["set"]:
        first += timedelta(days=1)       # it's dark: start with tomorrow

    days = []
    for n in range(DAYS_SHOWN):
        date = first + timedelta(days=n)
        di = info.get(date.isoformat())
        if not di:
            break
        slots = []
        for hr in range(24):
            t = datetime(date.year, date.month, date.day, hr)
            if t not in hours:
                slots.append(None)
                continue
            s, g, d = hours[t]
            centre = t + timedelta(minutes=30)
            daylight = di["rise"] <= centre <= di["set"]
            dc = dir_class(d)
            eff = effective(s, g)
            kite = kite_for(eff) if s >= MIN_KN else None
            slots.append(dict(hour=hr, speed=s, gust=g, eff=eff, dir=d, dir_class=dc,
                              daylight=daylight, kite=kite,
                              kiteable=daylight and kite is not None and dc != "offshore"))
        days.append(dict(date=date, slots=slots, verdict=day_verdict(slots), **di))
    return days


def day_verdict(slots):
    best, run = [], []
    for s in slots + [None]:
        if s and s["kiteable"]:
            run.append(s)
        else:
            if len(run) > len(best):
                best = run
            run = []
    if len(best) >= MIN_SESSION_HOURS:
        speeds = sorted(s["speed"] for s in best)
        effs = sorted(s["eff"] for s in best)
        return dict(go=True, start=best[0]["hour"], end=best[-1]["hour"] + 1,
                    kite=kite_for(effs[len(effs) // 2]) or best[0]["kite"],
                    side=all(s["dir_class"] == "ok" for s in best),
                    avg=sum(speeds) / len(speeds),
                    dir=best[len(best) // 2]["dir"])
    light = [s for s in slots if s and s["daylight"]]
    if not light:
        return dict(go=False, reason="no data")
    if any(s["speed"] >= MIN_KN and s["dir_class"] == "offshore" for s in light):
        return dict(go=False, reason="offshore")
    if any(s["speed"] >= MIN_KN and s["eff"] >= MAX_KN for s in light):
        return dict(go=False, reason="too strong")
    return dict(go=False, reason="too light")


# ---------------------------------------------------------------- drawing helpers
def F(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


SANS = "Inter-Regular.otf"
SANS_M = "Inter-Medium.otf"
SANS_SB = "Inter-SemiBold.otf"
SANS_XB = "Inter-ExtraBold.otf"
SERIF = "CrimsonText-Regular.ttf"
SERIF_I = "CrimsonText-Italic.ttf"
SERIF_SB = "CrimsonText-SemiBold.ttf"
MONO = "AnonymousPro-Regular.ttf"


def tw(d, s, f):
    return d.textlength(s, font=f)


def dashed(d, x0, y0, x1, y1, on=6, off=4, fill=DARK, width=1):
    length = math.hypot(x1 - x0, y1 - y0)
    n = 0.0
    while n < length:
        a, b = n / length, min(n + on, length) / length
        d.line([x0 + (x1 - x0) * a, y0 + (y1 - y0) * a,
                x0 + (x1 - x0) * b, y0 + (y1 - y0) * b], fill=fill, width=width)
        n += on + off


def dots(d, box, step=6, fill=MID):
    x0, y0, x1, y1 = box
    for y in range(int(y0) + 2, int(y1), step):
        for x in range(int(x0) + (2 if (y // step) % 2 else 5), int(x1), step):
            d.point((x, y), fill=fill)


def smooth(pts, k=4):
    """Catmull-Rom curve through the points."""
    if len(pts) < 3:
        return pts
    out, P = [], [pts[0]] + pts + [pts[-1]]
    for i in range(1, len(P) - 2):
        p0, p1, p2, p3 = P[i - 1], P[i], P[i + 1], P[i + 2]
        for j in range(k):
            t = j / k
            out.append(tuple(0.5 * (2 * p1[c] + (-p0[c] + p2[c]) * t
                                    + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t * t
                                    + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t ** 3)
                             for c in (0, 1)))
    out.append(pts[-1])
    return out


def arrow(d, cx, cy, deg_from, size, fill):
    """Arrow pointing where the wind blows TO (north = up)."""
    a = math.radians(deg_from + 180)
    s = size / 2

    def rot(pts):
        return [(cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a))
                for x, y in pts]
    d.line(rot([(0, s), (0, -s)]), fill=fill, width=2)
    d.polygon(rot([(0, -s - 1), (s * 0.55, -s * 0.15), (-s * 0.55, -s * 0.15)]), fill=fill)


def compass(deg):
    n = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
         "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return n[int((deg % 360) / 22.5 + 0.5) % 16]


def day_name(day, now, short=False):
    if day["date"] == now.date():
        return "Today"
    if day["date"] == now.date() + timedelta(days=1):
        return "Tomorrow"
    return day["date"].strftime("%a" if short else "%A")


# ---------------------------------------------------------------- the dashboard
STYLE = "clear"   # "clear", "big" or "glance"

# Darker greys read better on the Kindle's e-ink than the light ones used on screen.
INK, INK2, INK3 = 0, 45, 95


def short_reason(v):
    return v["reason"]


def draw_band(d, days, now, M, band):
    d.rectangle([0, 0, W, band], fill=BLACK)
    nxt = next((day for day in days if day["verdict"]["go"]), None)
    d.text((M, 12), SPOT_NAME.upper() + "  ·  NEXT SESSION", font=F(SANS_SB, 17), fill=LIGHT)
    upd = f"updated {now:%a %H:%M}"
    uf = F(SANS_M, 17)
    d.text((W - M - tw(d, upd, uf), 12), upd, font=uf, fill=LIGHT)
    # sunrise / sunset for the first day shown, centred in the top line
    if days:
        sun = f"{days[0]['rise']:%H:%M}  –  {days[0]['set']:%H:%M}"
        sx = W / 2 - (tw(d, sun, uf) + 26) / 2 + 40
        cxs, cys = sx + 8, 23
        d.ellipse([cxs - 5, cys - 5, cxs + 5, cys + 5], fill=LIGHT)
        for a in range(0, 360, 45):
            r = math.radians(a)
            d.line([cxs + 7.5 * math.cos(r), cys + 7.5 * math.sin(r),
                    cxs + 10 * math.cos(r), cys + 10 * math.sin(r)], fill=LIGHT, width=2)
        d.text((sx + 24, 12), sun, font=uf, fill=LIGHT)
    if nxt:
        v = nxt["verdict"]
        d.text((M - 3, 34), day_name(nxt, now), font=F(SANS_XB, 60), fill=WHITE)
        detail = (f"{v['start']:02d}–{v['end']:02d}h  ·  {v['avg']:.0f} kn {compass(v['dir'])}"
                  + ("  ·  side-shore" if v["side"] else ""))
        d.text((M, band - 34), detail, font=F(SANS_SB, 22), fill=WHITE)
        kf = F(SANS_XB, 84)
        d.text((W - M - tw(d, v["kite"], kf), 26), v["kite"], font=kf, fill=WHITE)
        name = kite_name(v["kite"])
        nf = F(SANS_SB, 20)
        d.text((W - M - tw(d, name, nf), band - 32), name, font=nf, fill=WHITE)
    else:
        d.text((M - 3, 34), "Not this week", font=F(SANS_XB, 60), fill=WHITE)
        d.text((M, band - 34), f"no kiteable wind in the next {len(days)} days",
               font=F(SANS_SB, 22), fill=WHITE)


def draw_chart(d, days, now, M, top, bottom):
    lx0, lx1 = M + 34, W - M
    cy0, cy1 = top + 34, bottom
    ymax = 34

    def Y(kn):
        return cy1 - min(kn, ymax) / ymax * (cy1 - cy0)

    sl = [s for day in days for s in day["slots"]]
    N = max(len(sl), 1)

    def X(i):
        return lx0 + (i + 0.5) / N * (lx1 - lx0)

    # light shading for the kiteable wind range
    d.rectangle([lx0, Y(min(MAX_KN, ymax)), lx1, Y(MIN_KN)], fill=232)
    for i, s in enumerate(sl):
        if s and not s["daylight"]:
            dots(d, (X(i) - 1.6, cy0, X(i) + 2, cy1), step=5, fill=INK3)
    for kn in (10, 20, 30):
        d.text((M, Y(kn) - 11), f"{kn}", font=F(SANS_M, 18), fill=INK2)
    cw = (lx1 - lx0) / max(len(days), 1)
    for k, day in enumerate(days):
        cx = lx0 + k * cw
        if k:
            d.line([cx, cy0 - 32, cx, cy1 + 10], fill=INK3, width=2)
        d.text((cx + 6, cy0 - 33), day_name(day, now, short=True), font=F(SANS_SB, 21), fill=INK)
    pts = [(X(i), s) for i, s in enumerate(sl) if s]
    gp = smooth([(x, Y(s["gust"])) for x, s in pts])
    wp = smooth([(x, Y(s["speed"])) for x, s in pts])
    for a, b in zip(gp, gp[1:]):
        dashed(d, a[0], a[1], b[0], b[1], on=3, off=2, fill=INK2, width=2)
    d.line(wp, fill=BLACK, width=4, joint="curve")
    d.line([lx0, cy1, lx1, cy1], fill=BLACK, width=2)
    i = 0
    while i < len(sl):
        if sl[i] and sl[i]["kiteable"]:
            j = i
            while j < len(sl) and sl[j] and sl[j]["kiteable"]:
                j += 1
            if j - i >= MIN_SESSION_HOURS:
                xa, xb = X(i), X(j - 1)
                d.line([xa, cy1 + 7, xb, cy1 + 7], fill=BLACK, width=4)
                d.line([xa, cy1 + 1, xa, cy1 + 13], fill=BLACK, width=3)
                d.line([xb, cy1 + 1, xb, cy1 + 13], fill=BLACK, width=3)
            i = j
        else:
            i += 1
    return lx0, cw


def draw_cards(d, days, lx0, cw, top, big):
    for k, day in enumerate(days):
        cx = lx0 + k * cw
        v = day["verdict"]
        light = [s for s in day["slots"] if s and s["daylight"]] or [s for s in day["slots"] if s]
        if not light:
            continue
        peak = max(light, key=lambda s: s["speed"])
        col = BLACK if v["go"] else INK3
        num = f"{peak['speed']:.0f}"
        bf = F(SERIF_SB, 60 if big else 54)
        d.text((cx + 4, top - 10), num, font=bf, fill=col)
        bw = tw(d, num, bf)
        d.text((cx + 8 + bw, top + 6), "kn", font=F(SANS_M, 17), fill=INK2)
        # direction: small arrow with the compass point right next to it
        arrow(d, cx + 18 + bw, top + 39, peak["dir"], 20, col)
        d.text((cx + 33 + bw, top + 28), compass(peak["dir"]), font=F(SANS_SB, 17), fill=INK)
        y = top + (78 if big else 66)
        if v["go"]:
            d.text((cx + 4, y), f"GO  {v['start']:02d}–{v['end']:02d}h",
                   font=F(SANS_XB, 22 if big else 21), fill=BLACK)
        else:
            d.text((cx + 4, y), v["reason"], font=F(SANS_M, 19), fill=INK3)
        if day["tmax"] is not None:
            d.text((cx + 4, y + (40 if big else 32)), f"{day['tmax']:.0f}° / {day['tmin']:.0f}°",
                   font=F(SANS_M, 17), fill=INK2)


def draw_glance(d, days, now, M, top):
    """No chart: one big row per day."""
    rows = days[:5]
    rh = (H - top - 8) / len(rows)
    for k, day in enumerate(rows):
        y = top + k * rh
        v = day["verdict"]
        light = [s for s in day["slots"] if s and s["daylight"]] or [s for s in day["slots"] if s]
        peak = max(light, key=lambda s: s["speed"])
        if k:
            d.line([M, y, W - M, y], fill=LIGHT, width=2)
        col = BLACK if v["go"] else INK3
        label = "Today" if day["date"] == now.date() else day["date"].strftime("%a")
        d.text((M, y + rh / 2 - 17), label, font=F(SANS_XB, 28), fill=col)
        # wind
        num = f"{peak['speed']:.0f}"
        nf = F(SANS_XB, 40)
        x = 190
        d.text((x, y + rh / 2 - 26), num, font=nf, fill=col)
        nw = tw(d, num, nf)
        d.text((x + nw + 6, y + rh / 2 - 18), f"kn  gust {peak['gust']:.0f}", font=F(SANS_M, 18), fill=INK2)
        d.text((x + nw + 6, y + rh / 2 + 2), compass(peak["dir"]), font=F(SANS_SB, 18), fill=INK)
        arrow(d, 440, y + rh / 2, peak["dir"], 30, col)
        # verdict
        if v["go"]:
            d.rounded_rectangle([490, y + 10, W - M, y + rh - 10], radius=8, fill=BLACK)
            d.text((506, y + rh / 2 - 26), f"{v['kite']}  {v['start']:02d}–{v['end']:02d}h",
                   font=F(SANS_XB, 26), fill=WHITE)
            d.text((506, y + rh / 2 + 4), kite_name(v["kite"]), font=F(SANS_M, 17), fill=LIGHT)
        else:
            d.text((506, y + rh / 2 - 13), v["reason"], font=F(SANS_M, 22), fill=INK3)


def render(data, now, style=None):
    style = style or STYLE
    days = build_days(data, now)
    img = Image.new("L", (W, H), WHITE)
    d = ImageDraw.Draw(img)
    M = 22
    band = 140
    draw_band(d, days, now, M, band)
    if style == "glance":
        draw_glance(d, days, now, M, band + 4)
    elif style == "big":
        lx0, cw = draw_chart(d, days, now, M, band + 10, band + 210)
        draw_cards(d, days, lx0, cw, band + 250, big=True)
    else:
        lx0, cw = draw_chart(d, days, now, M, band + 10, band + 260)
        draw_cards(d, days, lx0, cw, band + 292, big=False)
    return img


def main():
    now = datetime.now(ZoneInfo(TZ))
    if "--demo" in sys.argv:
        data = demo_forecast(now)
    elif "--file" in sys.argv:
        data = json.load(open(sys.argv[sys.argv.index("--file") + 1]))
    else:
        data = fetch_forecast()
    img = render(data, now)
    SITE.mkdir(parents=True, exist_ok=True)
    img.save(SITE / "kite.png", optimize=True)
    img.rotate(KINDLE_ROTATE, expand=True).save(SITE / "kite-kindle.png", optimize=True)
    print("wrote", SITE / "kite.png", "and", SITE / "kite-kindle.png")


if __name__ == "__main__":
    main()
