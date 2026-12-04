"""Option chains for the Structure One App (v365).

Source: Charles Schwab's Market Data API when its three secrets are set and the weekly sign-in is
still valid (real-time quotes, greeks from Schwab), otherwise Yahoo Finance via yfinance (about 15
minutes delayed, personal use). The page says which one it is reading.

Per symbol (chains/<SYM>.json):
  exp  the listed expiries nearest the 7 / 10 / 14 / 21 DTE targets (counted from the entry day,
       inside 7-21 DTE; a shared expiry is listed once), calls and puts near the money:
       rows [strike, bid, ask, last, volume, open interest, iv, delta, gamma, theta, vega]
       (the greeks only from Schwab; the page computes them itself from Yahoo's prices)
  atm  every listed expiry 0-35 days out (SPY / QQQ: Fridays and the first expiry on/after each
       FOMC decision): [expiry, ATM strike, call mid, put mid]. HEPS reads the straddle of the first
       expiry on/after T0 as the live implied move (what options price for the event now).
chains/index.json: run stamp, source, the Schwab sign-in age, and every symbol's spot + atm table.

Runs in session only (9:35 AM - 4:10 PM New York, trading days) unless FORCE=1.
Never prints a secret.
"""
import base64
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

SYMS = ["SPY", "QQQ", "AAPL", "AMD", "AMZN", "AVGO", "GOOG", "INTC", "META", "MSFT", "MU",
        "NFLX", "NVDA", "TSLA", "BAC", "JPM", "CVX", "OXY", "XOM", "GLD", "SLV", "USO"]
DAILY = {"SPY", "QQQ"}
TARGETS = (7, 10, 14, 21)
DTE_MIN, DTE_MAX, ATM_MAX = 7, 21, 35
# the page's holiday list (HOLX), kept in step
HOLX = {"2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26",
        "2027-05-31", "2027-06-18", "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
EARLY = {"2026-11-27": 13 * 60, "2026-12-24": 13 * 60, "2027-11-26": 13 * 60}
NY = ZoneInfo("America/New_York")
OUT = "out_chains"
SCHWAB = "https://api.schwabapi.com"


# ---------------------------------------------------------------- calendar
def is_td(d):
    return d.weekday() < 5 and d.isoformat() not in HOLX


def entry_day(now):
    """The page's entryDay(): today during a session (before its close), otherwise the next session."""
    d = now.date()
    m = now.hour * 60 + now.minute
    if is_td(d) and m < EARLY.get(d.isoformat(), 16 * 60):
        return d
    d += timedelta(days=1)
    while not is_td(d):
        d += timedelta(days=1)
    return d


def in_session(now):
    d = now.date()
    m = now.hour * 60 + now.minute
    return is_td(d) and 9 * 60 + 35 <= m <= EARLY.get(d.isoformat(), 16 * 60) + 10


def fomc_dates():
    try:
        with open("out/site/heps/radar.json") as f:
            return sorted(json.load(f).get("fomc") or [])
    except Exception:
        return []


# ---------------------------------------------------------------- helpers
def num(v, nd=2):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f) or f <= -998:      # Schwab writes -999 for "none"
        return None
    return round(f, nd)


def mid(bid, ask, mark, last):
    if bid and ask and bid > 0 and ask > 0:
        return round((bid + ask) / 2, 3)
    return mark if mark and mark > 0 else (last if last and last > 0 else None)


def pick_targets(exps, ent):
    """exps: list of iso dates. Nearest listed expiry to each target inside 7-21 DTE, listed once."""
    cand = []
    for e in exps:
        try:
            n = (date.fromisoformat(e) - ent).days
        except ValueError:
            continue
        if DTE_MIN <= n <= DTE_MAX:
            cand.append((e, n))
    out = {}
    for t in TARGETS:
        if not cand:
            break
        e, n = min(cand, key=lambda x: (abs(x[1] - t), -x[1]))
        out.setdefault(e, {"e": e, "dte": n, "t": []})["t"].append(t)
    return sorted(out.values(), key=lambda x: x["dte"])


def pick_atm(exps, today, sym, fomc):
    keep = []
    for e in sorted(exps):
        try:
            ed = date.fromisoformat(e)
        except ValueError:
            continue
        n = (ed - today).days
        if n < 0 or n > ATM_MAX:
            continue
        keep.append(e)
    if sym not in DAILY:
        return keep
    sel = {e for e in keep if date.fromisoformat(e).weekday() == 4}
    for f in fomc:
        after = [e for e in keep if e >= f]
        if after:
            sel.add(after[0])
    return sorted(sel)


def width(sg, dte):
    return 0.12 if not sg else min(0.25, max(0.05, 2.5 * sg * math.sqrt(max(dte, 1) / 365)))


# ---------------------------------------------------------------- Schwab
class Schwab:
    def __init__(self):
        self.key = os.environ.get("SCHWAB_APP_KEY", "").strip()
        self.secret = os.environ.get("SCHWAB_APP_SECRET", "").strip()
        self.refresh = os.environ.get("SCHWAB_REFRESH_TOKEN", "").strip()
        self.token = None
        self.state = "not set up"

    def login(self):
        if not (self.key and self.secret and self.refresh):
            return False
        body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": self.refresh}).encode()
        auth = base64.b64encode((self.key + ":" + self.secret).encode()).decode()
        req = urllib.request.Request(SCHWAB + "/v1/oauth/token", data=body, method="POST", headers={
            "Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                self.token = json.load(r).get("access_token")
        except urllib.error.HTTPError as e:
            self.state = "sign-in expired" if e.code in (400, 401) else "sign-in error %d" % e.code
            print("schwab login:", e.code)
            return False
        except Exception as e:
            self.state = "sign-in error"
            print("schwab login:", type(e).__name__)
            return False
        self.state = "ok" if self.token else "sign-in error"
        return bool(self.token)

    def get(self, path, **q):
        url = SCHWAB + path + "?" + urllib.parse.urlencode(q)
        for attempt in range(3):
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.token, "Accept": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=40) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(5 + attempt * 5)
                    continue
                raise
        raise RuntimeError("rate limited")

    def opens(self, syms, today):
        """v381 · the official regular-session open and the previous official close for each symbol (Schwab quotes).
        Only today's: a quote whose trade time is not today, or with no open yet (before 9:30), is left out."""
        d = self.get("/marketdata/v1/quotes", symbols=",".join(syms), fields="quote", indicative="false")
        out = {}
        for s in syms:
            q = (d.get(s) or {}).get("quote") or {}
            o, pc = num(q.get("openPrice")), num(q.get("closePrice"))
            t = q.get("tradeTime") or q.get("quoteTime")
            try:
                day = datetime.fromtimestamp(int(t) / 1000, NY).date() if t else None
            except Exception:
                day = None
            if o and o > 0 and day == today:
                out[s] = [o, pc]
        return out

    def expiries(self, sym):
        d = self.get("/marketdata/v1/expirationchain", symbol=sym)
        return sorted({x.get("expirationDate", "")[:10] for x in d.get("expirationList", []) if x.get("expirationDate")})

    def chain(self, sym, d0, d1, count):
        d = self.get("/marketdata/v1/chains", symbol=sym, contractType="ALL", strikeCount=count,
                     includeUnderlyingQuote="true", strategy="SINGLE", fromDate=d0, toDate=d1)
        u = d.get("underlying") or {}
        spot = num(d.get("underlyingPrice")) or num(u.get("last")) or num(u.get("mark"))
        out = {}
        for key, call in (("callExpDateMap", True), ("putExpDateMap", False)):
            for ek, strikes in (d.get(key) or {}).items():
                e = ek.split(":")[0]
                for _, lst in strikes.items():
                    for o in lst or []:
                        k = num(o.get("strikePrice"), 4)
                        if k is None:
                            continue
                        iv = num(o.get("volatility"), 3)
                        iv = round(iv / 100, 4) if iv is not None and iv > 0 else None
                        row = [k, num(o.get("bid")), num(o.get("ask")), num(o.get("last")),
                               int(o.get("totalVolume") or 0), int(o.get("openInterest") or 0), iv,
                               num(o.get("delta"), 4), num(o.get("gamma"), 5), num(o.get("theta"), 4), num(o.get("vega"), 4),
                               num(o.get("mark"))]
                        out.setdefault(e, {"c": [], "p": []})["c" if call else "p"].append(row)
        return spot, out


# ---------------------------------------------------------------- Yahoo
def y_sigma(tk):
    try:
        h = tk.history(period="3mo", interval="1d", auto_adjust=False)["Close"].dropna()
        last = float(h.iloc[-1]) if len(h) else None
        r = [math.log(h.iloc[i] / h.iloc[i - 1]) for i in range(max(1, len(h) - 20), len(h))]
        if len(r) < 10:
            return None, last
        mu = sum(r) / len(r)
        return math.sqrt(sum((x - mu) ** 2 for x in r) / (len(r) - 1) * 252), last
    except Exception:
        return None, None


def y_rows(df):
    out = []
    for _, r in df.iterrows():
        k = num(r.get("strike"), 4)
        if k is None:
            continue
        iv = num(r.get("impliedVolatility"), 4)
        if iv is not None and not (0.03 <= iv <= 3):
            iv = None          # Yahoo's placeholder IVs when there is no quote: the page solves IV from the mid instead
        vol, oi = num(r.get("volume"), 0), num(r.get("openInterest"), 0)
        out.append([k, num(r.get("bid")), num(r.get("ask")), num(r.get("lastPrice")),
                    int(vol) if vol is not None else None, int(oi) if oi is not None else None, iv])
    return out


def y_chain(tk, e):
    for attempt in range(3):
        try:
            ch = tk.option_chain(e)
            return {"c": y_rows(ch.calls), "p": y_rows(ch.puts)}
        except Exception as ex:
            print(" yahoo", e, "retry", attempt, type(ex).__name__)
            time.sleep(2 + attempt * 3)
    return None


# ---------------------------------------------------------------- assembly
def near(rows, lo, hi):
    return [r for r in rows if lo <= r[0] <= hi and (r[1] or r[2] or r[3])]


def atm_row(e, side, spot):
    if not spot or not side or not side["c"] or not side["p"]:
        return None
    ks = sorted({r[0] for r in side["c"]} & {r[0] for r in side["p"]})
    if not ks:
        return None
    k = min(ks, key=lambda x: abs(x - spot))
    c = next(r for r in side["c"] if r[0] == k)
    p = next(r for r in side["p"] if r[0] == k)
    cm = mid(c[1], c[2], c[11] if len(c) > 11 else None, c[3])
    pm = mid(p[1], p[2], p[11] if len(p) > 11 else None, p[3])
    if not cm or not pm:
        return None
    return [e, k, round(cm, 3), round(pm, 3)]


def main():
    now = datetime.now(NY)
    if not in_session(now) and os.environ.get("FORCE") != "1":
        print("outside the session:", now.isoformat())
        return 2
    today, ent, fomc = now.date(), entry_day(now), fomc_dates()
    sw = Schwab()
    use_sw = sw.login()
    src = "schwab" if use_sw else "yahoo"
    auth_date = os.environ.get("SCHWAB_AUTH_DATE", "").strip()
    try:
        auth_age = (today - date.fromisoformat(auth_date)).days if auth_date else None
    except ValueError:
        auth_age = None
    prev, prev_full = {}, {}
    try:
        with open("prev_index.json") as f:
            prev_full = json.load(f)
            prev = prev_full.get("symbols", {})
    except Exception:
        pass
    refresh_atm = use_sw or os.environ.get("FORCE") == "1" or (now.minute < 30 and now.hour in (10, 12, 14)) or (now.hour == 15 and now.minute >= 30)
    yf = None
    if not use_sw:
        import yfinance as yf  # noqa: F811
    os.makedirs(OUT, exist_ok=True)
    stamp = datetime.now(ZoneInfo("UTC")).isoformat(timespec="seconds")
    idx = {"generated": stamp, "asof_et": now.strftime("%Y-%m-%d %H:%M"), "entry": ent.isoformat(), "src": src,
           "source": ("Charles Schwab Market Data API" if use_sw else "Yahoo Finance via yfinance · about 15 minutes delayed · personal use"),
           "schwab": sw.state, "schwab_age": auth_age, "symbols": {}}
    # v381 · official opens (Schwab), kept for the day: the page uses them for today's C1 open and the gap; the feed's first
    # 1-minute bar (Yahoo) sometimes carries a stray print instead of the opening cross. Carried over from the last run when Schwab is down.
    opn = None
    if use_sw and (now.hour, now.minute) >= (9, 31):
        try:
            got = sw.opens(SYMS, today)
            if got:
                opn = {"date": today.isoformat(), "at": now.strftime("%H:%M"), "src": "schwab", "o": got}
        except Exception as e:
            print("schwab opens:", type(e).__name__, str(e)[:120])
    if not opn and isinstance(prev_full.get("opens"), dict) and prev_full["opens"].get("date") == today.isoformat():
        opn = prev_full["opens"]
    if opn:
        idx["opens"] = opn
        print("opens", opn.get("src"), opn.get("at"), len(opn.get("o") or {}), "of", len(SYMS))
    for s in SYMS:
        rec = {"sym": s, "generated": stamp, "asof_et": idx["asof_et"], "entry": ent.isoformat(), "src": src,
               "source": idx["source"], "exp": [], "atm": []}
        try:
            if use_sw:
                exps = sw.expiries(s)
                tg = pick_targets(exps, ent)
                if tg:
                    spot, mp = sw.chain(s, tg[0]["e"], tg[-1]["e"], 80 if s in DAILY else 50)
                    rec["spot"] = spot
                    for x in tg:
                        side = mp.get(x["e"])
                        if not side:
                            continue
                        lo, hi = (spot * 0.75, spot * 1.25) if spot else (0, 1e12)
                        rec["exp"].append({"e": x["e"], "dte": x["dte"], "t": x["t"],
                                           "c": [r[:11] for r in near(side["c"], lo, hi)], "p": [r[:11] for r in near(side["p"], lo, hi)]})
                ae = pick_atm(exps, today, s, fomc)
                if ae:
                    spot2, mp2 = sw.chain(s, ae[0], ae[-1], 4)
                    rec["spot"] = rec.get("spot") or spot2
                    for e in ae:
                        a = atm_row(e, mp2.get(e), rec["spot"])
                        if a:
                            rec["atm"].append(a)
                time.sleep(0.6)
            else:
                tk = yf.Ticker(s)
                exps = list(tk.options or [])
                sg, last = y_sigma(tk)
                try:
                    p0 = tk.fast_info.get("last_price")
                except Exception:
                    p0 = None
                spot = float(p0) if p0 and p0 > 0 else last
                rec["spot"] = num(spot)
                got = {}
                for x in pick_targets(exps, ent):
                    side = y_chain(tk, x["e"])
                    if side is None:
                        continue
                    got[x["e"]] = side
                    w = width(sg, x["dte"])
                    lo, hi = (spot * (1 - w), spot * (1 + w)) if spot else (0, 1e12)
                    rec["exp"].append({"e": x["e"], "dte": x["dte"], "t": x["t"],
                                       "c": near(side["c"], lo, hi), "p": near(side["p"], lo, hi)})
                    time.sleep(0.3)
                if refresh_atm:
                    for e in pick_atm(exps, today, s, fomc):
                        side = got.get(e) or y_chain(tk, e)
                        a = atm_row(e, side, spot)
                        if a:
                            rec["atm"].append(a)
                        if e not in got:
                            time.sleep(0.3)
                else:
                    rec["atm"] = [a for a in (prev.get(s, {}).get("atm") or []) if a and a[0] >= today.isoformat()]
                    rec["atm_asof"] = prev.get(s, {}).get("atm_asof")
            if refresh_atm or use_sw:
                rec["atm_asof"] = idx["asof_et"]
        except Exception as e:
            rec["error"] = (type(e).__name__ + ": " + str(e))[:160]
            print(s, "error", rec["error"])
        with open(os.path.join(OUT, s + ".json"), "w") as f:
            json.dump(rec, f, separators=(",", ":"))
        idx["symbols"][s] = {"spot": rec.get("spot"), "atm": rec["atm"], "atm_asof": rec.get("atm_asof"),
                             "exp": [[x["e"], x["dte"], len(x["c"]), len(x["p"])] for x in rec["exp"]], "error": rec.get("error")}
        print(s, src, rec.get("spot"), [(x["e"], x["dte"], x["t"], len(x["c"]), len(x["p"])) for x in rec["exp"]], "atm", len(rec["atm"]))
    with open(os.path.join(OUT, "index.json"), "w") as f:
        json.dump(idx, f, separators=(",", ":"))
    ok = sum(1 for v in idx["symbols"].values() if v["exp"])
    print("source", src, "· schwab", sw.state, "· symbols with chains:", ok, "of", len(SYMS))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
