# Structure One feed · FED-RATE ODDS FROM KALSHI (Feed 434, 5 Dec 2026) → data/rates.json
#   Kalshi's public market data (no key): series KXFEDDECISION, "Fed decision in <month>?", one market per outcome
#   (Hike 25bps · Fed maintains rate · Hike >25bps · Cut 25bps · Cut >25bps). For the next three open meetings it saves each
#   outcome's probability (the mid of the yes bid / ask, else the last trade), the volume and open interest, and the change
#   since the previous session's last save. A daily line per meeting is kept in "hist" (for a later replay).
#   Copied figures only; a failure keeps the previous file untouched. Read-only; one request per run.
import datetime as dt
import json
import os
import sys
import urllib.request
from zoneinfo import ZoneInfo

NY, UTC = ZoneInfo("America/New_York"), dt.timezone.utc
OUT = os.environ.get("RATES_OUT") or "data/rates.json"
PREV = os.environ.get("RATES_PREV") or OUT   # the loop writes to its temp folder and reads the last saved file
HOSTS = ["https://external-api.kalshi.com/trade-api/v2", "https://api.elections.kalshi.com/trade-api/v2"]
SERIES = "KXFEDDECISION"
ORDER = ["Cut >25bps", "Cut 25bps", "Fed maintains rate", "Hike 25bps", "Hike >25bps"]


def fetch(path):
    err = None
    for h in HOSTS:
        try:
            req = urllib.request.Request(h + path, headers={"Accept": "application/json", "User-Agent": "structure-one-feed"})
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.load(r), h
        except Exception as e:
            err = e
    raise RuntimeError(f"kalshi: {type(err).__name__} {str(err)[:120]}")


def num(x):
    try:
        if x is None or x == "":
            return None
        return float(x)
    except Exception:
        return None


def price(m, k):
    """a price in dollars (0-1): the *_dollars field if present, else the cents field / 100"""
    d = num(m.get(k + "_dollars"))
    if d is not None:
        return d
    c = num(m.get(k))
    return c / 100 if c is not None else None


def prob(m):
    b, a, l = price(m, "yes_bid"), price(m, "yes_ask"), price(m, "last_price")
    if b is not None and a is not None and 0 < a and b <= a and (a - b) <= 0.15:
        return round((a + b) / 2 * 100, 1)
    if l is not None and l > 0:
        return round(l * 100, 1)
    if b is not None and a is not None and a > 0:
        return round((a + b) / 2 * 100, 1)
    return None


def label(m):
    t = (m.get("yes_sub_title") or m.get("subtitle") or m.get("title") or m.get("ticker") or "").strip()
    return t


def main():
    now = dt.datetime.now(NY)
    try:
        try:
            old = json.load(open(OUT))
        except Exception:
            old = json.load(open(PREV))
    except Exception:
        old = {}
    js, host = fetch(f"/events?series_ticker={SERIES}&status=open&with_nested_markets=true&limit=20")
    evs = js.get("events") or []
    rows = []
    for e in evs:
        ms = e.get("markets") or []
        out = []
        for m in ms:
            p = prob(m)
            if p is None:
                continue
            out.append({"o": label(m), "p": p, "bid": price(m, "yes_bid"), "ask": price(m, "yes_ask"), "last": price(m, "last_price"),
                        "vol": num(m.get("volume_fp") or m.get("volume")), "oi": num(m.get("open_interest_fp") or m.get("open_interest")),
                        "tk": m.get("ticker")})
        if not out:
            continue
        close = None
        for m in ms:
            for k in ("expected_expiration_time", "close_time", "expiration_time"):
                if m.get(k):
                    close = m[k]
                    break
            if close:
                break
        out.sort(key=lambda r: (ORDER.index(r["o"]) if r["o"] in ORDER else 99, r["o"]))
        rows.append({"ev": e.get("event_ticker"), "title": e.get("title"), "close": close,
                     "date": (close or "")[:10], "outcomes": out,
                     "vol": sum((r["vol"] or 0) for r in out) or None})
    rows.sort(key=lambda r: r["close"] or "9999")
    rows = rows[:3]
    if not rows:
        raise RuntimeError("kalshi: no open Fed decision events")
    # change since the previous session's last save (prob points)
    prevd = old.get("prevClose") or {}
    today = now.date().isoformat()
    if old.get("date") and old.get("date") != today:
        prevd = {r["ev"]: {o["o"]: o["p"] for o in r["outcomes"]} for r in old.get("meetings", [])}
    for r in rows:
        pv = prevd.get(r["ev"], {})
        for o in r["outcomes"]:
            if o["o"] in pv and pv[o["o"]] is not None:
                o["chg"] = round(o["p"] - pv[o["o"]], 1)
        top = max(r["outcomes"], key=lambda o: o["p"])
        r["lead"] = {"o": top["o"], "p": top["p"]}
        hk = sum(o["p"] for o in r["outcomes"] if o["o"].lower().startswith("hike"))
        ct = sum(o["p"] for o in r["outcomes"] if o["o"].lower().startswith("cut"))
        r["hike"], r["cut"] = round(hk, 1), round(ct, 1)
    hist = old.get("hist") or {}
    for r in rows:
        hist.setdefault(r["ev"], {})[today] = {o["o"]: o["p"] for o in r["outcomes"]}
    for k in list(hist):
        if len(hist[k]) > 400:
            hist[k] = dict(sorted(hist[k].items())[-400:])
    J = {"generated": dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "at": now.strftime("%H:%M"), "date": today,
         "tz": "America/New_York", "src": "Kalshi · " + SERIES, "url": "https://kalshi.com/markets/kxfeddecision",
         "note": "Feed 434: Kalshi Fed-decision markets (public data). p = probability % (mid of yes bid/ask, else last trade); "
                 "chg = points since the previous session's last save; hike / cut = sum of the hike / cut outcomes. Copied figures only.",
         "meetings": rows, "prevClose": prevd, "hist": hist}
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(J, f, separators=(",", ":"))
    os.replace(tmp, OUT)
    r0 = rows[0]
    print(f"rates {now:%H:%M} ET · {host.split('/')[2]} · {len(rows)} meetings · next {r0['date']} lead {r0['lead']['o']} {r0['lead']['p']}% "
          f"(hike {r0['hike']} · cut {r0['cut']})")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("rates failed:", str(e)[:200])
    sys.exit(0)
