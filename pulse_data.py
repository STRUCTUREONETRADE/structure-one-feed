# Structure One feed · DATA EDITION OF MARKET PULSE (Feed 453, 15 Dec 2026) → data/pulse_data.json + data/earn_data.json
#   A Market Pulse edition built from data alone, so the page and the Windows app stay complete when DEV's written edition
#   (news/pulse.json, AI research) is missing or late. Same shape as DEV's file, plus the price fields the page's merge adds.
#   No AI and no writing: every figure is copied from a file or a named source with its time, and every sentence is a fixed
#   template filled with those figures (English and Spanish). Nothing is estimated; a section whose source fails is left out.
#   Sources: the feed's own files (data/h1.json, context.json, rates.json, ivhist.json, global read), us-market-data (breadth),
#   the Forex Factory weekly calendar (US economic events), the Nasdaq earnings calendar, and Yahoo Finance headline RSS per symbol.
#   Modes by the ET clock: "pre" before 9:30 AM (overnight futures, the economic calendar for today), "close" after 4:00 PM
#   (the session's close, the calendar for the next session). Holidays and weekends: nothing.
#   DEV's edition always wins when it is for the same session: the page and the app use this one only when DEV's is older.
#   earn_data.json: the 17 stocks' next report date from the Nasdaq calendar (same shape as news/earn.json); the page uses a date from
#   it only when DEV's earn.json has no current date for that symbol.
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
OUT = os.environ.get("PDATA_OUT") or "data/pulse_data.json"
EOUT = os.environ.get("EDATA_OUT") or "data/earn_data.json"
SYMS = ["AAPL", "AMZN", "GOOG", "META", "MSFT", "NFLX", "NVDA", "TSLA", "AMD", "MU", "AVGO", "INTC", "JPM", "BAC",
        "SPY", "QQQ", "GLD", "SLV", "CVX", "OXY", "XOM", "USO"]
ETFS = {"SPY", "QQQ", "GLD", "SLV", "USO"}
STOCKS = [s for s in SYMS if s not in ETFS]
NAME = {"AAPL": "Apple", "AMZN": "Amazon", "GOOG": "Alphabet", "META": "Meta", "MSFT": "Microsoft", "NFLX": "Netflix",
        "NVDA": "Nvidia", "TSLA": "Tesla", "AMD": "AMD", "MU": "Micron", "AVGO": "Broadcom", "INTC": "Intel", "JPM": "JPMorgan",
        "BAC": "Bank of America", "SPY": "SPY", "QQQ": "QQQ", "GLD": "GLD", "SLV": "SLV", "CVX": "Chevron", "OXY": "Occidental",
        "XOM": "Exxon", "USO": "USO"}
SECTOR_OF = {"AAPL": "Technology", "MSFT": "Technology", "NVDA": "Technology", "AMD": "Technology", "MU": "Technology",
             "AVGO": "Technology", "INTC": "Technology", "GOOG": "Communication", "META": "Communication", "NFLX": "Communication",
             "AMZN": "Consumer disc.", "TSLA": "Consumer disc.", "JPM": "Financials", "BAC": "Financials", "CVX": "Energy",
             "OXY": "Energy", "XOM": "Energy"}
SECT_ES = {"Energy": "energía", "Utilities": "servicios públicos", "Staples": "consumo básico", "Financials": "financieras",
           "Real estate": "bienes raíces", "Technology": "tecnología", "Industrials": "industriales", "Health care": "salud",
           "Materials": "materiales", "Communication": "comunicaciones", "Consumer disc.": "consumo discrecional"}
# NYSE: full holidays and 1:00 PM closes (same list as the feed's workflows)
HOL = {"2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
       "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
HALF = {"2026-11-27", "2026-12-24", "2027-11-26"}
DOW = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DOWL = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DOW_ES = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
DOWL_ES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MON_ES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36",
      "Accept": "application/json, text/plain, */*"}
LOG = []
ES = {}


def log(*a):
    m = " ".join(str(x) for x in a)
    LOG.append(m)
    print(m, flush=True)


def es(en, sp):
    if en and sp and en not in ES:
        ES[en] = sp
    return en


def fetch(url, tries=2, timeout=25):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise last


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        log("missing", path, e)
        return None


def is_td(d):
    return d.weekday() < 5 and d.isoformat() not in HOL


def next_td(d):
    x = d + dt.timedelta(days=1)
    while not is_td(x):
        x += dt.timedelta(days=1)
    return x


def prev_td(d):
    x = d - dt.timedelta(days=1)
    while not is_td(x):
        x -= dt.timedelta(days=1)
    return x


def pct(x, nd=2):
    return ("+" if x >= 0 else "−") + f"{abs(x):.{nd}f}%"


def money(x):
    return f"${x:,.2f}"


def lvl(x, nd=2):
    return f"{x:,.{nd}f}"


def t12(t):
    """'16:03' → '4:03 PM' (a time copied from a feed file)."""
    try:
        h, m = int(str(t)[:2]), int(str(t)[3:5])
        return hm12(h, m)
    except Exception:  # noqa: BLE001
        return str(t or "—")


def dlab(d):
    return f"{DOW[d.weekday()]} {d.day} {MON[d.month - 1]}"


def dlab_es(d):
    return f"{DOW_ES[d.weekday()]} {d.day} {MON_ES[d.month - 1]}"


def hm12(h, m):
    ap = "PM" if h >= 12 else "AM"
    return f"{(h + 11) % 12 + 1}:{m:02d} {ap}"


# ---------------------------------------------------------------- prices (the same computations as the page's merge)
def structure(c):
    def sma(n, end):
        return sum(c[end - n + 1:end + 1]) / n
    L = len(c) - 1
    C, A, B, D = c[L], sma(10, L), sma(20, L), sma(40, L)
    d20 = (C / B - 1) * 100
    avg = sum(abs(c[i] / c[i - 1] - 1) * 100 for i in range(max(1, L - 19), L + 1)) / min(20, L)
    if B > D and C > B:
        st, tone = ("STRETCHED", "execute") if d20 > 5 * avg else ("HEALTHY TREND", "trigger")
    elif B > D and C > D:
        st, tone = "PULLBACK", "execute"
    elif B > D:
        st, tone = "DEEP PULLBACK", "discipline"
    elif C < B:
        st, tone = "DOWNTREND", "discipline"
    else:
        st, tone = "RECLAIM", "state"
    return dict(st=st, tone=tone, C=C, A=A, B=B, D=D, d20=d20, d40=(C / D - 1) * 100, rising=D > sma(40, L - 5))


STATE_ES = {"DOWNTREND": "TENDENCIA BAJISTA", "HEALTHY TREND": "TENDENCIA SANA", "STRETCHED": "EXTENDIDO", "PULLBACK": "RETROCESO",
            "DEEP PULLBACK": "RETROCESO PROFUNDO", "RECLAIM": "RECUPERACIÓN"}
ORDER = ["HEALTHY TREND", "STRETCHED", "RECLAIM", "PULLBACK", "DEEP PULLBACK", "DOWNTREND"]


def price_fields(doc, feed):
    daily = feed.get("daily") or {}
    last = (daily.get("SPY") or [[None]])[-1][0]
    if not last:
        return None
    ld = dt.date.fromisoformat(last)
    doc["chgLabel"] = es(DOW[ld.weekday()] + " close", "cierre " + DOW_ES[ld.weekday()])
    doc["map"] = {}
    for s in SYMS:
        rows = daily.get(s) or []
        if len(rows) < 2:
            continue
        m = doc["map"][s] = {}
        m["spark"] = [[r[0], round(r[4], 2)] for r in rows[-22:]]
        m["last"], m["prev"], m["lastDate"] = round(rows[-1][4], 2), round(rows[-2][4], 2), rows[-1][0]
        m["c"] = round((m["last"] / m["prev"] - 1) * 100, 2)
        m["src"] = "h1"
        m["sparkNote"] = es("Closes: Structure One feed (GitHub) · Schwab prices", "Cierres: feed de Structure One (GitHub) · precios de Schwab")
    fresh = sorted([[s, doc["map"][s]["c"]] for s in SYMS if s in doc["map"] and doc["map"][s]["lastDate"] == last], key=lambda x: -x[1])
    doc["movers"] = {"lead": fresh[:6], "lag": fresh[-6:][::-1]}
    label = es("Daily closes · " + doc["chgLabel"], "Cierres diarios · cierre " + DOW_ES[ld.weekday()])
    doc["snap"] = []
    for s in ("SPY", "QQQ", "NVDA"):
        rows = daily.get(s) or []
        if len(rows) < 46:
            continue
        k = structure([r[4] for r in rows])
        order = " > ".join(x[0] for x in sorted([["MA10", k["A"]], ["MA20", k["B"]], ["MA40", k["D"]]], key=lambda x: -x[1]))
        w = rows[-20:]
        hi = max(w, key=lambda r: r[4])
        lo = min(w, key=lambda r: r[4])
        out = []
        t1 = f"Close {pct(k['d20'], 1)} vs MA20 · {pct(k['d40'], 1)} vs MA40"
        out.append([es("Daily MAs", "MAs diarias"), es(t1, f"Cierre {pct(k['d20'], 1)} vs MA20 · {pct(k['d40'], 1)} vs MA40")])
        t2 = f"{order} · MA40 {'rising' if k['rising'] else 'falling'}"
        out.append([es("MA stack", "Orden de MAs"), es(t2, f"{order} · MA40 {'subiendo' if k['rising'] else 'bajando'}")])
        for lab, labes, r, at, ates in (("20-session high", "Máximo de 20 sesiones", hi, "at the high · today", "en el máximo · hoy"),
                                        ("20-session low", "Mínimo de 20 sesiones", lo, "at the low · today", "en el mínimo · hoy")):
            es(lab, labes)
            if r[0] == last:
                out.append([lab, es(at, ates)])
            else:
                rd = dt.date.fromisoformat(r[0])
                p = pct((r[4] / k["C"] - 1) * 100, 1)
                out.append([lab, es(f"{p} away · set {rd.day} {MON[rd.month - 1]}", f"{p} de distancia · marcado el {rd.day} {MON_ES[rd.month - 1]}")])
        doc["snap"].append({"sym": s, "state": es(k["st"], STATE_ES[k["st"]]), "tone": k["tone"], "rows": out})
    doc["snapLabel"], doc["snapSrc"] = label, "h1"
    rows_t, n20, n40, tot = [], 0, 0, 0
    for s in SYMS:
        rows = daily.get(s) or []
        if len(rows) < 46:
            continue
        k = structure([r[4] for r in rows])
        tot += 1
        n20 += k["C"] > k["B"]
        n40 += k["C"] > k["D"]
        es(k["st"], STATE_ES[k["st"]])
        rows_t.append([s, k["st"], k["tone"], round(k["d20"], 1)])
    rows_t.sort(key=lambda r: (ORDER.index(r[1]), -r[3]))
    note = es(f"Above daily MA20: {n20} of {tot} · above MA40: {n40} of {tot}", f"Sobre la MA20 diaria: {n20} de {tot} · sobre la MA40: {n40} de {tot}")
    doc["trend"] = {"label": label, "src": "h1", "rows": rows_t, "note": note}
    doc["banner"] = {"sym": "SPY", "src": "h1", "bars": [[r[0], round(r[1], 2), round(r[2], 2), round(r[3], 2), round(r[4], 2)] for r in (daily.get("SPY") or [])[-100:]]}
    doc["bars"] = {s: [[r[0], round(r[1], 2), round(r[2], 2), round(r[3], 2), round(r[4], 2), int(r[5] or 0)] for r in (daily.get(s) or [])[-120:]] for s in SYMS}
    return ld


# ---------------------------------------------------------------- outside sources
def ff_calendar(days):
    """US events for the given ET dates from the Forex Factory weekly calendar: {date: [[time, event, forecast, prior, h|m|l]]}."""
    out = {d: [] for d in days}
    seen = set()
    for wk in ("thisweek", "nextweek"):
        try:
            J = json.loads(fetch(f"https://nfs.faireconomy.media/ff_calendar_{wk}.json"))
        except Exception as e:  # noqa: BLE001
            log("calendar", wk, "failed:", e)
            continue
        for ev in J:
            if ev.get("country") != "USD":
                continue
            try:
                t = dt.datetime.fromisoformat(ev["date"]).astimezone(NY)
            except Exception:  # noqa: BLE001
                continue
            d = t.date().isoformat()
            if d not in out:
                continue
            imp = {"High": "h", "Medium": "m", "Low": "l"}.get(ev.get("impact"), "l")
            title = str(ev.get("title") or "").strip()
            key = (d, t.hour, t.minute, title)
            if not title or key in seen or ev.get("impact") == "Holiday":
                continue
            seen.add(key)
            allday = t.hour == 0 and t.minute == 0
            out[d].append([("—" if allday else hm12(t.hour, t.minute)), title, str(ev.get("forecast") or "—") or "—",
                           str(ev.get("previous") or "—") or "—", imp, t.hour * 60 + t.minute])
    for d in out:
        out[d].sort(key=lambda r: r[5])
    return out


def nasdaq_earnings(start, n_days=30):
    """{SYM: {d, t}} for the 17 stocks from the Nasdaq earnings calendar, the next report within n_days calendar days."""
    found = {}
    d = start
    end = start + dt.timedelta(days=n_days)
    fails = 0
    while d <= end and fails < 4:
        if d.weekday() < 5:
            try:
                J = json.loads(fetch(f"https://api.nasdaq.com/api/calendar/earnings?date={d.isoformat()}"))
                rows = ((J.get("data") or {}).get("rows")) or []
                for r in rows:
                    s = str(r.get("symbol") or "").upper()
                    if s == "GOOGL":
                        s = "GOOG"
                    if s in STOCKS and s not in found:
                        tm = str(r.get("time") or "")
                        found[s] = {"d": d.isoformat(), "t": "BMO" if "pre" in tm else "AMC" if "after" in tm else "DMT" if "not" not in tm and tm else "TNS"}
                time.sleep(0.4)
            except Exception as e:  # noqa: BLE001
                fails += 1
                log("nasdaq earnings", d, "failed:", e)
        d += dt.timedelta(days=1)
    return found


def yahoo_news(sym, n=3):
    try:
        raw = fetch(f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={sym}&region=US&lang=en-US")
        root = ET.fromstring(raw)
    except Exception as e:  # noqa: BLE001
        log("headlines", sym, "failed:", e)
        return []
    items = []
    for it in root.iter("item"):
        t = (it.findtext("title") or "").strip()
        u = (it.findtext("link") or "").strip()
        pd = (it.findtext("pubDate") or "").strip()
        try:
            when = dt.datetime.strptime(pd, "%a, %d %b %Y %H:%M:%S %z").astimezone(NY)
        except Exception:  # noqa: BLE001
            when = None
        if t and u.startswith("http") and when:
            items.append((when, t, u))
    items.sort(key=lambda x: x[0], reverse=True)
    return items[:n]


def breadth_smd():
    """Advancers / decliners and cap-weight (SPY) vs equal-weight (RSP) from us-market-data's daily closes."""
    try:
        import io
        import pandas as pd
        meta = json.loads(fetch("https://raw.githubusercontent.com/sungholee0221-ops/us-market-data/data/meta.json"))
        df = pd.read_parquet(io.BytesIO(fetch("https://raw.githubusercontent.com/sungholee0221-ops/us-market-data/data/prices.parquet", timeout=90)))
    except Exception as e:  # noqa: BLE001
        log("breadth failed:", e)
        return None
    df = df.sort_values(["ticker", "date"])
    last2 = df.groupby("ticker").tail(2)
    lastd = str(df["date"].max())[:10]
    adv = dec = 0
    chg = {}
    for t, g in last2.groupby("ticker"):
        if len(g) < 2 or str(g["date"].iloc[-1])[:10] != lastd:
            continue
        c = (g["close"].iloc[-1] / g["close"].iloc[-2] - 1) * 100
        chg[t] = c
        adv += c > 0
        dec += c < 0
    if "SPY" not in chg:
        return None
    d = dt.date.fromisoformat(lastd)
    lab = f"{adv + dec} tickers in us-market-data · {DOW[d.weekday()]} close (cap weight = SPY, equal weight = RSP)"
    es(lab, f"{adv + dec} tickers en us-market-data · cierre {DOW_ES[d.weekday()]} (ponderado por capitalización = SPY, ponderado igual = RSP)")
    return {"adv": int(adv), "dec": int(dec), "cw": round(chg["SPY"], 2), "ew": round(chg["RSP"], 2) if "RSP" in chg else None,
            "label": lab, "src": "smd", "date": lastd, "metaDate": meta.get("last_date")}


# ---------------------------------------------------------------- the edition
def main():
    now = dt.datetime.now(NY)
    if os.environ.get("PDATA_NOW"):  # testing only: run as of a given ET time, e.g. 2026-12-14T16:25
        now = dt.datetime.fromisoformat(os.environ["PDATA_NOW"]).replace(tzinfo=NY)
    force = os.environ.get("PDATA_MODE")
    today = now.date()
    if not is_td(today) and not force:
        log("not a trading day: nothing to do")
        return 0
    m = now.hour * 60 + now.minute
    mode = force or ("pre" if m < 9 * 60 + 30 else "close" if m >= 16 * 60 or (today.isoformat() in HALF and m >= 13 * 60) else None)
    if mode not in ("pre", "close"):
        log("in session: the data edition runs before 9:30 AM or after the close")
        return 0
    feed, ctxf, rates, ivh = load("data/h1.json"), load("data/context.json"), load("data/rates.json"), load("data/ivhist.json")
    if not feed or not ctxf:
        log("feed or context file missing: no edition")
        return 1
    C = ctxf.get("ctx") or {}
    if mode == "pre" and ctxf.get("date") != today.isoformat():
        log(f"the context file is from {ctxf.get('date')}, not this morning: waiting for the pre-market context job")
        return 1
    clock_day = today if mode == "pre" else next_td(today)
    doc = {"run": {"mode": mode, "date": today.isoformat(), "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "data": 1}}
    ld = price_fields(doc, feed)
    if not ld:
        log("no daily rows: no edition")
        return 1
    if mode == "close" and ld != today:
        log(f"the feed's last daily close is {ld}, not today: waiting for the 4:00 PM close")
        return 1
    D, Dw, Dwl = ld, DOW[ld.weekday()], DOWL[ld.weekday()]
    Des, Dwles = DOW_ES[ld.weekday()], DOWL_ES[ld.weekday()]
    doc["edition"] = es("Data edition · " + ("closing" if mode == "close" else "pre-market"), "Edición de datos · " + ("cierre" if mode == "close" else "antes de la apertura"))
    doc["asofText"] = f"{hm12(now.hour, now.minute)} ET"
    doc["dateText"] = f"{DOW[today.weekday()]} · {today.day} {MON[today.month - 1]} {today.year}"
    es(doc["dateText"], f"{DOW_ES[today.weekday()]} · {today.day} {MON_ES[today.month - 1]} {today.year}")
    doc["basis"] = es(f"{Dwl}'s close" + (" and overnight futures" if mode == "pre" else " · data only, no news read"),
                      f"Cierre del {Dwles}" + (" y futuros de la noche" if mode == "pre" else " · solo datos, sin lectura de noticias"))
    mp = doc["map"]

    def cx(k):
        x = C.get(k)
        return x if x and x.get("p") is not None else None

    # ---- tape and ticker (the order DEV uses)
    tape = []
    idx = (("es", "S&P 500"), ("nq", "Nasdaq-100")) if mode == "pre" else (("spx", "S&P 500"), ("ndx", "Nasdaq-100"))
    for k, n in idx:
        x = cx(k)
        if x:
            tape.append([n + (" futures" if mode == "pre" else ""), lvl(x["p"]), round(x["c"], 2)])
            es(n + " futures", "Futuros del " + n)
    y = cx("y10")
    if y:
        tape.append(["10-yr yield", f"{y['p']:.3f}% ({'+' if y['c'] >= 0 else '−'}{abs(y['c']):.1f} bp)", None])
        es("10-yr yield", "Rendimiento a 10 años")
    for k, n in (("vix", "VIX"), ("wti", "WTI"), ("brent", "Brent"), ("gold", "Gold"), ("silver", "Silver"), ("dxy", "Dollar index"), ("btc", "Bitcoin (24h)")):
        x = cx(k)
        if x:
            v = lvl(x["p"]) if k in ("vix", "dxy") else ("$" + lvl(x["p"], 0) if k == "btc" else "$" + lvl(x["p"]))
            tape.append([n, v, round(x["pct"] if k == "vix" else x["c"], 2)])
    for a, b in (("Gold", "Oro"), ("Silver", "Plata"), ("Dollar index", "Índice dólar"), ("Bitcoin (24h)", "Bitcoin (24 h)")):
        es(a, b)
    doc["tape"], doc["tapeSrc"] = tape, "ctx"
    doc["tapeLabel"] = es(f"{'Pre-market' if mode == 'pre' else Dw + ' close'} · figures from the feed's context file at {t12(ctxf.get('at'))} ET (Schwab and Yahoo data)",
                          f"{'Antes de la apertura' if mode == 'pre' else 'Cierre ' + Des} · cifras del archivo de contexto del feed a las {t12(ctxf.get('at'))} ET (datos de Schwab y Yahoo)")
    tick = []
    for k, n in (("spx", "S&P 500"), ("ndx", "Nasdaq-100"), ("dji", "Dow"), ("vix", "VIX")):
        x = cx(k)
        if x:
            tick.append([n, lvl(x["p"]), round(x["pct"] if k == "vix" else x["c"], 2)])
    doc["ticker"] = tick

    # ---- sectors
    srows = ((ctxf.get("sectors") or {}).get("rows")) or []
    doc["sectors"] = sorted([[r[0], round(r[1], 2)] for r in srows], key=lambda r: -r[1])
    doc["sectorsSrc"] = "ctx"
    doc["sectorsLabel"] = es(f"Sector ETFs · {Dw} close", f"ETF sectoriales · cierre {Des}")

    # ---- global
    def grow(keys):
        out = []
        for k in keys:
            x = cx(k)
            if x:
                out.append([x["n"], lvl(x["p"]), round(x["c"], 2)])
        return out
    ga, ge = grow(("n225", "hsi", "sse", "ks11", "twii")), grow(("dax", "ftse", "cac", "sx5e"))
    gr = ctxf.get("global") or {}
    a_d = (C.get("n225") or {}).get("d")
    e_t = (C.get("dax") or {}).get("t") or "—"
    e_d = (C.get("dax") or {}).get("d") or ""
    glab_a = es(f"Asia · {dlab(dt.date.fromisoformat(a_d)) if a_d else '—'} close", f"Asia · cierre {dlab_es(dt.date.fromisoformat(a_d)) if a_d else '—'}")
    e_closed = e_t >= "11:30"
    glab_e = es(f"Europe · {dlab(dt.date.fromisoformat(e_d)) if e_d else '—'} {'close' if e_closed else 'in-session, ' + e_t + ' ET'}",
                f"Europa · {dlab_es(dt.date.fromisoformat(e_d)) if e_d else '—'} {'cierre' if e_closed else 'en sesión, ' + e_t + ' ET'}")
    note = None
    if gr.get("asia") is not None:
        act = "ACTIVE" if gr.get("active") else "QUIET"
        note = es(f"The feed's overnight-session read is {act} (Asia mean {pct(gr['asia'])}, Euro STOXX 50 {pct(gr.get('eu') or 0)}).",
                  f"La lectura de la sesión nocturna del feed es {'ACTIVA' if gr.get('active') else 'TRANQUILA'} (media de Asia {pct(gr['asia'])}, Euro STOXX 50 {pct(gr.get('eu') or 0)}).")
    doc["global"] = {"asia": {"label": glab_a, "rows": ga}, "europe": {"label": glab_e, "rows": ge}, "note": note, "noteSrc": "ctx", "src": "ctx"}

    # ---- volatility and Fed odds
    vol = {"vxn": "—", "src": "kalshi"}
    v = cx("vix")
    if v:
        vol.update({"vix": f"{v['p']:.2f}", "vixChg": round(v["c"], 2), "vixLabel": es(f"VIX · {Dw if mode == 'close' else 'pre-market'} {t12(v.get('t'))} ET (feed)", f"VIX · {Des if mode == 'close' else 'antes de la apertura'} {t12(v.get('t'))} ET (feed)")})
    mt = ((rates or {}).get("meetings") or [None])[0]
    if mt and mt.get("outcomes"):
        hike = sum(o.get("p", 0) for o in mt["outcomes"] if str(o.get("o", "")).lower().startswith("hike"))
        cut = sum(o.get("p", 0) for o in mt["outcomes"] if str(o.get("o", "")).lower().startswith("cut"))
        hold = sum(o.get("p", 0) for o in mt["outcomes"] if "maintain" in str(o.get("o", "")).lower())
        md = dt.date.fromisoformat(mt["date"])
        vol["hike"] = round(hike)
        vol["hikeNote"] = es(f"Kalshi's {MON[md.month - 1]} {md.day} market at {t12(rates.get('at'))} ET: hike {hike:.1f}%, hold {hold:.1f}%, cut {cut:.1f}%.",
                             f"Mercado de Kalshi del {md.day} de {MON_ES[md.month - 1]} a las {t12(rates.get('at'))} ET: alza {hike:.1f}%, sin cambio {hold:.1f}%, recorte {cut:.1f}%.")
    doc["vol"] = vol

    # ---- breadth
    br = breadth_smd()
    doc["breadth"] = br or {}

    # ---- futures / session line and tone
    if mode == "pre":
        f = [f"{n} {pct(C[k]['c'])}" for k, n in (("es", "S&P 500 futures"), ("nq", "Nasdaq-100 futures"), ("ym", "Dow futures")) if cx(k)]
        fs = [f"{n} {pct(C[k]['c'])}" for k, n in (("es", "futuros del S&P 500"), ("nq", "futuros del Nasdaq-100"), ("ym", "futuros del Dow")) if cx(k)]
        ft = f"Pre-market at {t12(ctxf.get('at'))} ET: " + ", ".join(f) + " (feed)." if f else None
        fte = f"Antes de la apertura, {t12(ctxf.get('at'))} ET: " + ", ".join(fs) + " (feed)." if fs else None
        doc["futures"] = {"text": es(ft, fte), "src": "ctx"} if ft else {"text": None, "src": "ctx"}
    else:
        bars = [b for b in (feed.get("h1") or {}).get("SPY", []) if str(b[0]).startswith(today.isoformat())]
        if len(bars) >= 2:
            hi = max(bars, key=lambda b: b[4])
            lo = min(bars, key=lambda b: b[4])
            def hl(b):
                h = int(str(b[0])[11:13])
                return hm12(h, 0)
            spy = mp.get("SPY", {})
            ft = (f"Session: SPY's first hourly close ({hl(bars[0])}) was {money(bars[0][4])}; its highest hourly close {money(hi[4])} ({hl(hi)}), "
                  f"its lowest {money(lo[4])} ({hl(lo)}); it closed at {money(spy.get('last', bars[-1][4]))} ({pct(spy.get('c', 0))}) (feed).")
            fte = (f"Sesión: el primer cierre horario de SPY ({hl(bars[0])}) fue {money(bars[0][4])}; su cierre horario más alto {money(hi[4])} ({hl(hi)}), "
                   f"el más bajo {money(lo[4])} ({hl(lo)}); cerró en {money(spy.get('last', bars[-1][4]))} ({pct(spy.get('c', 0))}) (feed).")
            doc["futures"] = {"text": es(ft, fte), "src": "h1"}
        else:
            doc["futures"] = {"text": None, "src": "h1"}
    base = cx("es") if mode == "pre" else cx("spx")
    if base:
        bc = base["c"]
        vx = (v or {}).get("c", 0)
        on = "RISK-ON" if bc >= 0.3 and vx <= 0 else "RISK-OFF" if bc <= -0.3 and vx >= 0 else "MIXED"
        top = doc["sectors"][:2]
        bot = doc["sectors"][-2:][::-1]
        sec_en = (f"; the strongest sectors were {', '.join(f'{n.lower()} ({pct(c)})' for n, c in top)} and the weakest {', '.join(f'{n.lower()} ({pct(c)})' for n, c in bot)}" if top else "")
        sec_es = (f"; los sectores más fuertes fueron {', '.join(f'{SECT_ES.get(n, n)} ({pct(c)})' for n, c in top)} y los más débiles {', '.join(f'{SECT_ES.get(n, n)} ({pct(c)})' for n, c in bot)}" if top else "")
        if mode == "pre":
            t = f"S&P 500 futures are {pct(bc)} at {t12(base.get('t'))} ET{sec_en.replace('were', 'were (last session)')}." + (f" The VIX is at {v['p']:.2f}." if v else "")
            te = f"Los futuros del S&P 500 van {pct(bc)} a las {t12(base.get('t'))} ET{sec_es.replace('fueron', 'fueron (sesión anterior)')}." + (f" El VIX está en {v['p']:.2f}." if v else "")
        else:
            nd = cx("ndx")
            t = f"The S&P 500 closed at {lvl(base['p'])} ({pct(bc)})" + (f" and the Nasdaq-100 at {lvl(nd['p'])} ({pct(nd['c'])})" if nd else "") + sec_en + "." + (f" The VIX ended at {v['p']:.2f} ({'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f} points)." if v else "")
            te = f"El S&P 500 cerró en {lvl(base['p'])} ({pct(bc)})" + (f" y el Nasdaq-100 en {lvl(nd['p'])} ({pct(nd['c'])})" if nd else "") + sec_es + "." + (f" El VIX terminó en {v['p']:.2f} ({'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f} puntos)." if v else "")
        t += " (Data edition: figures only, no news read.)"
        te += " (Edición de datos: solo cifras, sin lectura de noticias.)"
        doc["tone"] = {"on": on, "text": es(t, te)}
        if doc["futures"].get("text"):
            es(doc["tone"]["text"] + " " + doc["futures"]["text"], ES[doc["tone"]["text"]] + " " + ES[doc["futures"]["text"]])

    # ---- earnings (the 17 stocks): Nasdaq calendar, merged with DEV's earn.json dates when those are current
    ern = nasdaq_earnings(today, 45)
    dev = load("news/earn.json") or {}
    earn_list = {}
    for s in STOCKS:
        devd = [e for e in (dev.get("list") or {}).get(s, []) if e.get("d", "") >= today.isoformat()]
        if devd:
            earn_list[s] = {"d": devd[0]["d"], "t": devd[0].get("t", "TNS"), "src": "dev"}
        elif s in ern:
            earn_list[s] = dict(ern[s], src="nasdaq")
    soon = sorted([(e["d"], s, e) for s, e in earn_list.items() if (dt.date.fromisoformat(e["d"]) - today).days <= 14])
    TT = {"BMO": ("before the open", "antes de la apertura"), "AMC": ("after the close", "después del cierre"), "DMT": ("during market hours", "en horario de mercado"), "TNS": ("time not stated", "hora sin confirmar")}
    doc["earnings"] = []
    for d, s, e in soon:
        dd = dt.date.fromisoformat(d)
        tx = es(f"{dlab(dd)} · {TT[e['t']][0]}", f"{dlab_es(dd)} · {TT[e['t']][1]}")
        doc["earnings"].append([s, tx, "watch", "EARNINGS WINDOW", "dev-earn" if e["src"] == "dev" else "nasdaq-earn"])

    # ---- the economic calendar (today for "pre", the next session for "close")
    cal = ff_calendar([clock_day.isoformat()])
    rows = [r[:5] for r in cal.get(clock_day.isoformat(), [])]
    half = clock_day.isoformat() in HALF
    rows.append(["9:30 AM", "US market opens", "—", "—", "m"])
    rows.append(["1:00 PM" if half else "4:00 PM", "US market closes (early close)" if half else "US market closes", "—", "—", "m"])
    for d, s, e in soon:
        if d == clock_day.isoformat():
            rows.append([{"BMO": "8:00 AM", "AMC": "4:05 PM"}.get(e["t"], "—"), f"{NAME[s]} ({s}) earnings ({TT[e['t']][0]})", "—", "—", "h"])
    def mins(r):
        mm = re.match(r"(\d+):(\d+) (AM|PM)", r[0])
        if not mm:
            return -1
        h = int(mm.group(1)) % 12 + (12 if mm.group(3) == "PM" else 0)
        return h * 60 + int(mm.group(2))
    rows.sort(key=mins)
    es("US market opens", "Abre el mercado de EE. UU.")
    es("US market closes", "Cierra el mercado de EE. UU.")
    es("US market closes (early close)", "Cierra el mercado de EE. UU. (cierre anticipado)")
    for s in STOCKS:
        for k, (a, b) in TT.items():
            es(f"{NAME[s]} ({s}) earnings ({a})", f"Resultados de {NAME[s]} ({s}) ({b})")
    doc["clock"], doc["clockFor"], doc["clockSrc"] = rows, clock_day.isoformat(), "ff-cal"

    # ---- hover boxes: the close, the sector's move, the IV, and the latest headlines (titles as published, in English)
    sect = {r[0]: r[1] for r in doc["sectors"]}
    c14 = (ivh or {}).get("c14") or {}
    sources = {
        "h1": {"name": "Structure One feed (GitHub) · Schwab prices, Yahoo volume", "url": "https://github.com/STRUCTUREONETRADE/structure-one-feed"},
        "ctx": {"name": "Structure One feed · market context (Schwab and Yahoo data)", "url": "https://github.com/STRUCTUREONETRADE/structure-one-feed/blob/main/data/context.json"},
        "kalshi": {"name": "Structure One feed · Kalshi Fed-decision odds (rates.json)", "url": "https://github.com/STRUCTUREONETRADE/structure-one-feed/blob/main/data/rates.json"},
        "smd": {"name": "us-market-data (GitHub) · daily closes, updated after each session", "url": "https://github.com/sungholee0221-ops/us-market-data"},
        "ff-cal": {"name": "Forex Factory · economic calendar (US events, ET)", "url": "https://www.forexfactory.com/calendar"},
        "nasdaq-earn": {"name": "Nasdaq · earnings calendar", "url": "https://www.nasdaq.com/market-activity/earnings"},
        "dev-earn": {"name": "DEV's earnings dates (company investor-relations pages)", "url": "https://github.com/STRUCTUREONETRADE/structure-one-feed/blob/main/news/earn.json"},
        "pdata": {"name": "Structure One feed · Market Pulse data edition (pulse_data.py)", "url": "https://github.com/STRUCTUREONETRADE/structure-one-feed/blob/main/data/pulse_data.json"},
    }
    maptext = {}
    nheads = 0
    for s in SYMS:
        x = mp.get(s)
        if not x:
            continue
        sec = SECTOR_OF.get(s)
        why = f"Closed {Dwl} at {money(x['last'])} ({pct(x['c'])})" + (f", as {sec.lower()} moved {pct(sect[sec])} (sector ETF)" if sec and sec in sect else "") + "."
        whye = f"Cerró el {Dwles} en {money(x['last'])} ({pct(x['c'])})" + (f", mientras {SECT_ES[sec]} se movió {pct(sect[sec])} (ETF sectorial)" if sec and sec in sect else "") + "."
        e = earn_list.get(s)
        if e:
            dd = dt.date.fromisoformat(e["d"])
            why += f" Next report {dlab(dd)}, {TT[e['t']][0]}."
            whye += f" Próximo reporte {dlab_es(dd)}, {TT[e['t']][1]}."
        tags = [es(f"{pct(x['c'])} {Dw}", f"{pct(x['c'])} {Des}")]
        if sec and sec in sect:
            tags.append(es(f"{sec} {pct(sect[sec])}", f"{SECT_ES[sec].capitalize()} {pct(sect[sec])}"))
        ivs = c14.get(s) or {}
        if ivs:
            kd = sorted(ivs)[-1]
            tags.append(es(f"IV {ivs[kd]:.1f}%", f"VI {ivs[kd]:.1f}%"))
        if e and (dt.date.fromisoformat(e["d"]) - today).days <= 14:
            dd = dt.date.fromisoformat(e["d"])
            tags.append(es(f"Earnings {DOW[dd.weekday()]} {dd.day} {MON[dd.month - 1]}", f"Resultados {DOW_ES[dd.weekday()]} {dd.day} {MON_ES[dd.month - 1]}"))
        news = []
        for i, (when, t, u) in enumerate(yahoo_news(s)):
            key = f"yf-{s.lower()}-{i}"
            sources[key] = {"name": "Yahoo Finance · " + t[:140], "url": u}
            news.append({"t": t, "src": key, "d": f"{when.day} {MON[when.month - 1]}"})
            nheads += 1
        maptext[s] = {"why": es(why, whye), "tags": tags[:4], "news": news}
    doc["maptext"] = maptext

    # ---- 13 top stories, data only (the slot order DEV uses; a slot without data is left out, never padded)
    T = (dt.datetime.combine(today, dt.time(16, 0) if mode == "close" else dt.time(now.hour, now.minute), NY)).astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stories = []
    used_img = set()

    def story(title, titlees, body, bodyes, why, whyes, stat, statk, statkes, color, tag, tagtext, tagtextes, syms, img, src):
        if img in used_img:
            return
        used_img.add(img)
        stories.append({"title": es(title, titlees), "body": es(body, bodyes), "why": es(why, whyes), "src": src, "stat": stat,
                        "statK": es(statk, statkes), "color": color, "tag": tag, "tagText": es(tagtext, tagtextes), "syms": syms, "t": T, "img": img})

    def col(c):
        return "up" if c > 0.05 else "down" if c < -0.05 else "flat"

    def line(syms):
        return ", ".join(f"{NAME[s]} {money(mp[s]['last'])} ({pct(mp[s]['c'])})" for s in syms if s in mp)

    def head_of(syms):
        for s in syms:
            n = maptext.get(s, {}).get("news") or []
            if n:
                return n[0]["src"], n[0]["t"]
        return None, None
    wd, wdes = (Dwl, Dwles)
    spx, ndx = cx("spx"), cx("ndx")
    if mode == "close" and spx:
        b = f"The S&P 500 closed at {lvl(spx['p'])} ({pct(spx['c'])})" + (f" and the Nasdaq-100 at {lvl(ndx['p'])} ({pct(ndx['c'])})" if ndx else "") + f"; SPY {money(mp['SPY']['last'])} ({pct(mp['SPY']['c'])}), QQQ {money(mp['QQQ']['last'])} ({pct(mp['QQQ']['c'])}) (feed)."
        be = f"El S&P 500 cerró en {lvl(spx['p'])} ({pct(spx['c'])})" + (f" y el Nasdaq-100 en {lvl(ndx['p'])} ({pct(ndx['c'])})" if ndx else "") + f"; SPY {money(mp['SPY']['last'])} ({pct(mp['SPY']['c'])}), QQQ {money(mp['QQQ']['last'])} ({pct(mp['QQQ']['c'])}) (feed)."
        story(f"S&P 500 {pct(spx['c'])} at {wd}'s close", f"S&P 500 {pct(spx['c'])} al cierre del {wdes}", b, be,
              doc["futures"].get("text") or "", ES.get(doc["futures"].get("text") or "", ""), pct(spx["c"]), f"S&P 500, {Dw} close", f"S&P 500, cierre {Des}",
              col(spx["c"]), "macro", "Close", "Cierre", ["SPY", "QQQ"], "nyse", ["ctx", "h1"])
    elif mode == "pre":
        es_, nq_ = cx("es"), cx("nq")
        if es_:
            b = f"S&P 500 futures {pct(es_['c'])}" + (f", Nasdaq-100 futures {pct(nq_['c'])}" if nq_ else "") + f" at {t12(es_.get('t'))} ET; SPY closed {wd} at {money(mp['SPY']['last'])} ({pct(mp['SPY']['c'])}) (feed)."
            be = f"Futuros del S&P 500 {pct(es_['c'])}" + (f", futuros del Nasdaq-100 {pct(nq_['c'])}" if nq_ else "") + f" a las {t12(es_.get('t'))} ET; SPY cerró el {wdes} en {money(mp['SPY']['last'])} ({pct(mp['SPY']['c'])}) (feed)."
            story(f"S&P 500 futures {pct(es_['c'])} before the open", f"Futuros del S&P 500 {pct(es_['c'])} antes de la apertura", b, be,
                  "Futures before 9:30 AM are not a trigger: entries wait for completed 1-hour closes.", "Los futuros antes de las 9:30 AM no son un disparador: las entradas esperan cierres de 1 hora completos.",
                  pct(es_["c"]), f"S&P 500 futures, {t12(es_.get('t'))} ET", f"Futuros del S&P 500, {t12(es_.get('t'))} ET", col(es_["c"]), "macro", "Pre-market", "Antes de la apertura", ["SPY", "QQQ"], "nyse", ["ctx", "h1"])
    for grp, tt, tte, img, n, gn_en, gn_es in ((["AAPL", "MSFT", "GOOG", "AMZN", "META", "NFLX", "TSLA"], "Megacaps", "Megacaps", "screen", 4, "megacap", "las megacaps"),
                                         (["NVDA", "AMD", "AVGO", "INTC", "MU"], "Chips", "Chips", "chips", 4, "chip", "los chips"),
                                         (["JPM", "BAC", "XOM", "CVX"], "Financials · Energy", "Financieras · Energía", "bank", 4, "bank and energy", "bancos y energía")):
        g = sorted([s for s in grp if s in mp], key=lambda s: -abs(mp[s]["c"]))[:n]
        if not g:
            continue
        lead = g[0]
        hs, ht = head_of(g)
        b = line(g) + f" at {wd}'s close (feed)."
        be = line(g) + f" al cierre del {wdes} (feed)."
        if ht:
            b += f" Latest headline: “{ht}”."
            be += f" Último titular: “{ht}”."
        story(f"{NAME[lead]} {pct(mp[lead]['c'])} leads the {gn_en} moves", f"{NAME[lead]} {pct(mp[lead]['c'])} encabeza los movimientos de {gn_es}",
              b, be, "The biggest move of the group, ranked by size; the reason is in the linked headline when there is one.", "El mayor movimiento del grupo, ordenado por tamaño; la razón está en el titular enlazado cuando lo hay.",
              pct(mp[lead]["c"]), f"{lead}, {Dw} close", f"{lead}, cierre {Des}", col(mp[lead]["c"]), "sector", tt, tte, g, img, [k for k in (hs, "h1") if k])
    big = max([s for s in STOCKS if s in mp], key=lambda s: abs(mp[s]["c"]), default=None)
    if big:
        hs, ht = head_of([big])
        b = f"{NAME[big]} closed {wd} at {money(mp[big]['last'])} ({pct(mp[big]['c'])}), the largest move among the 17 stocks (feed)." + (f" Latest headline: “{ht}”." if ht else "")
        be = f"{NAME[big]} cerró el {wdes} en {money(mp[big]['last'])} ({pct(mp[big]['c'])}), el mayor movimiento entre las 17 acciones (feed)." + (f" Último titular: “{ht}”." if ht else "")
        img = {"NVDA": "nvidia", "AAPL": "apple", "GOOG": "google", "MSFT": "microsoft", "META": "meta", "AMZN": "amazon", "NFLX": "netflix", "TSLA": "tesla"}.get(big, "floor")
        story(f"{NAME[big]} {pct(mp[big]['c'])}: the session's biggest stock move", f"{NAME[big]} {pct(mp[big]['c'])}: el mayor movimiento de una acción en la sesión", b, be,
              "A large one-day move often brings a trigger on the next closes; the engine still waits for its own rules.", "Un movimiento grande de un día suele traer un disparador en los cierres siguientes; el motor igual espera sus propias reglas.",
              pct(mp[big]["c"]), f"{big}, {Dw} close", f"{big}, cierre {Des}", col(mp[big]["c"]), "sector", "Company", "Empresa", [big], img, [k for k in (hs, "h1") if k])
    g, s_ = cx("gold"), cx("silver")
    if "GLD" in mp and "SLV" in mp:
        b = f"GLD {money(mp['GLD']['last'])} ({pct(mp['GLD']['c'])}) and SLV {money(mp['SLV']['last'])} ({pct(mp['SLV']['c'])})" + (f"; gold futures ${lvl(g['p'])} ({pct(g['c'])}), silver ${lvl(s_['p'])} ({pct(s_['c'])}) at {t12(g.get('t'))} ET" if g and s_ else "") + " (feed)."
        be = f"GLD {money(mp['GLD']['last'])} ({pct(mp['GLD']['c'])}) y SLV {money(mp['SLV']['last'])} ({pct(mp['SLV']['c'])})" + (f"; futuros del oro ${lvl(g['p'])} ({pct(g['c'])}), plata ${lvl(s_['p'])} ({pct(s_['c'])}) a las {t12(g.get('t'))} ET" if g and s_ else "") + " (feed)."
        story(f"Metals: GLD {pct(mp['GLD']['c'])}, SLV {pct(mp['SLV']['c'])}", f"Metales: GLD {pct(mp['GLD']['c'])}, SLV {pct(mp['SLV']['c'])}", b, be,
              "GLD and SLV take TYPE 7 calls at ★★★★ on their own record.", "GLD y SLV toman calls del TIPO 7 con ★★★★ por su propio historial.",
              pct(mp["SLV"]["c"]), f"SLV, {Dw} close", f"SLV, cierre {Des}", col(mp["SLV"]["c"]), "sector", "Metals", "Metales", ["GLD", "SLV"], "gold", ["ctx", "h1"])
    w, b_ = cx("wti"), cx("brent")
    if w and "USO" in mp:
        b = f"WTI ${lvl(w['p'])} ({pct(w['c'])})" + (f", Brent ${lvl(b_['p'])} ({pct(b_['c'])})" if b_ else "") + f" at {t12(w.get('t'))} ET; USO {money(mp['USO']['last'])} ({pct(mp['USO']['c'])}), Occidental {money(mp['OXY']['last'])} ({pct(mp['OXY']['c'])}) (feed)."
        be = f"WTI ${lvl(w['p'])} ({pct(w['c'])})" + (f", Brent ${lvl(b_['p'])} ({pct(b_['c'])})" if b_ else "") + f" a las {t12(w.get('t'))} ET; USO {money(mp['USO']['last'])} ({pct(mp['USO']['c'])}), Occidental {money(mp['OXY']['last'])} ({pct(mp['OXY']['c'])}) (feed)."
        story(f"Oil: WTI {pct(w['c'])}" + (f", Brent {pct(b_['c'])}" if b_ else ""), f"Petróleo: WTI {pct(w['c'])}" + (f", Brent {pct(b_['c'])}" if b_ else ""), b, be,
              "Oil futures settle at 2:30 PM ET; a quote read after 6 PM is the next session's.", "Los futuros del petróleo liquidan a las 2:30 PM ET; una cotización leída después de las 6 PM es de la sesión siguiente.",
              f"${lvl(w['p'])}", f"WTI, {t12(w.get('t'))} ET", f"WTI, {t12(w.get('t'))} ET", col(w["c"]), "sector", "Oil", "Petróleo", ["OXY", "USO"], "oil", ["ctx", "h1"])
    if v:
        b = f"The VIX was at {v['p']:.2f} at {t12(v.get('t'))} ET, {'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f} points ({pct(v['pct'])}) (feed)."
        be = f"El VIX estaba en {v['p']:.2f} a las {t12(v.get('t'))} ET, {'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f} puntos ({pct(v['pct'])}) (feed)."
        story(f"VIX {v['p']:.2f} ({'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f})", f"VIX {v['p']:.2f} ({'+' if v['c'] >= 0 else '−'}{abs(v['c']):.2f})", b, be,
              "A higher VIX lifts option premiums: the HEPS premium read and the chain's IV show what you pay.", "Un VIX más alto encarece las primas: la lectura de prima de HEPS y la VI de la cadena muestran lo que pagas.",
              f"{v['p']:.2f}", f"VIX, {t12(v.get('t'))} ET", f"VIX, {t12(v.get('t'))} ET", "down" if v["c"] > 0 else "up", "macro", "Volatility", "Volatilidad", ["SPY"], "screen2", ["ctx"])
    if y or vol.get("hikeNote"):
        b = (f"The 10-year yield was {y['p']:.3f}% ({'+' if y['c'] >= 0 else '−'}{abs(y['c']):.1f} bp) at {t12(y.get('t'))} ET (feed). " if y else "") + (vol.get("hikeNote") or "")
        be = (f"El rendimiento a 10 años estaba en {y['p']:.3f}% ({'+' if y['c'] >= 0 else '−'}{abs(y['c']):.1f} pb) a las {t12(y.get('t'))} ET (feed). " if y else "") + (ES.get(vol.get("hikeNote") or "", ""))
        story("Rates: " + (f"10-year {y['p']:.3f}%" if y else "Fed odds") + (f", next Fed hike odds {vol['hike']}%" if "hike" in vol else ""),
              "Tasas: " + (f"10 años {y['p']:.3f}%" if y else "probabilidades de la Fed") + (f", probabilidad de alza en la próxima Fed {vol['hike']}%" if "hike" in vol else ""),
              b.strip(), be.strip(), "Rate headlines move SPY and QQQ inside an hour; the triggers still read completed closes.", "Los titulares de tasas mueven SPY y QQQ en menos de una hora; los disparadores siguen leyendo cierres completos.",
              (f"{y['p']:.3f}%" if y else f"{vol.get('hike', '—')}%"), "10-year yield" if y else "Fed hike odds (Kalshi)", "Rendimiento a 10 años" if y else "Probabilidad de alza (Kalshi)",
              "flat", "fed", "Rates", "Tasas", ["SPY"], "fed", ["ctx", "kalshi"])
    if ga or ge:
        b = "Asia: " + ", ".join(f"{r[0]} {pct(r[2])}" for r in ga) + ". Europe: " + ", ".join(f"{r[0]} {pct(r[2])}" for r in ge) + " (feed)." + (f" {note}" if note else "")
        be = "Asia: " + ", ".join(f"{r[0]} {pct(r[2])}" for r in ga) + ". Europa: " + ", ".join(f"{r[0]} {pct(r[2])}" for r in ge) + " (feed)." + (f" {ES.get(note, '')}" if note else "")
        story("World markets: Asia " + (pct(gr["asia"]) if gr.get("asia") is not None else "") + ", Europe " + (pct(gr.get("eu") or 0)), "Mercados del mundo: Asia " + (pct(gr["asia"]) if gr.get("asia") is not None else "") + ", Europa " + (pct(gr.get("eu") or 0)),
              b, be, "An ACTIVE overnight session is one of Genie's counted reads.", "Una sesión nocturna ACTIVA es una de las lecturas que Genie cuenta.",
              pct(gr["asia"]) if gr.get("asia") is not None else "—", "Asia mean (Nikkei, KOSPI, Taiwan, Hang Seng)", "Media de Asia (Nikkei, KOSPI, Taiwán, Hang Seng)",
              col(gr.get("asia") or 0), "global", "World markets", "Mercados del mundo", ["SPY"], "asia", ["ctx"])
    hi_ev = [r for r in rows if r[4] == "h" and "market" not in r[1]]
    if hi_ev:
        b = "; ".join(f"{r[0]} {r[1]} (forecast {r[2]}, prior {r[3]})" for r in hi_ev[:4]) + f" — {dlab(clock_day)} (Forex Factory calendar)."
        be = "; ".join(f"{r[0]} {r[1]} (pronóstico {r[2]}, anterior {r[3]})" for r in hi_ev[:4]) + f" — {dlab_es(clock_day)} (calendario de Forex Factory)."
        story(f"Economy: {hi_ev[0][1]} at {hi_ev[0][0]} {DOW[clock_day.weekday()]}", f"Economía: {hi_ev[0][1]} a las {hi_ev[0][0]} del {DOW_ES[clock_day.weekday()]}", b, be,
              "Data at 8:30 AM lands before the open and can set the morning gap.", "Los datos de las 8:30 AM llegan antes de la apertura y pueden marcar el gap de la mañana.",
              hi_ev[0][2] if hi_ev[0][2] != "—" else hi_ev[0][0], f"{hi_ev[0][1]} forecast" if hi_ev[0][2] != "—" else hi_ev[0][1], f"Pronóstico de {hi_ev[0][1]}" if hi_ev[0][2] != "—" else hi_ev[0][1],
              "flat", "macro", "Economy", "Economía", ["SPY"], "dollar", ["ff-cal"])
    ivl = sorted([(s, c14[s][sorted(c14[s])[-1]]) for s in SYMS if c14.get(s)], key=lambda x: -x[1])[:3]
    if ivl:
        b = "Highest 14-day ATM implied volatility at the last close: " + ", ".join(f"{s} {iv:.1f}%" for s, iv in ivl) + " (feed's daily IV record)."
        be = "Mayor volatilidad implícita ATM a 14 días al último cierre: " + ", ".join(f"{s} {iv:.1f}%" for s, iv in ivl) + " (registro diario de VI del feed)."
        story(f"Options: {ivl[0][0]} carries the richest IV at {ivl[0][1]:.1f}%", f"Opciones: {ivl[0][0]} tiene la VI más alta, {ivl[0][1]:.1f}%", b, be,
              "Higher IV means a dearer premium; the options plan's delta and DTE targets do not change.", "Una VI más alta significa una prima más cara; los objetivos de delta y DTE del plan de opciones no cambian.",
              f"{ivl[0][1]:.1f}%", f"{ivl[0][0]} 14-day ATM IV", f"VI ATM a 14 días de {ivl[0][0]}", "flat", "sector", "Options", "Opciones", [s for s, _ in ivl], "datacenter", ["h1"])
    if soon or hi_ev:
        parts = [f"{NAME[s]} {dlab(dt.date.fromisoformat(d))} ({TT[e['t']][0]})" for d, s, e in soon[:5]]
        parts_es = [f"{NAME[s]} {dlab_es(dt.date.fromisoformat(d))} ({TT[e['t']][1]})" for d, s, e in soon[:5]]
        b = ("Earnings ahead: " + ", ".join(parts) + "." if parts else "No report among the 17 stocks in the next two weeks.") + (f" Next session's main data: {hi_ev[0][1]} at {hi_ev[0][0]}." if hi_ev else "")
        be = ("Resultados por venir: " + ", ".join(parts_es) + "." if parts_es else "Ningún reporte entre las 17 acciones en las próximas dos semanas.") + (f" Dato principal de la próxima sesión: {hi_ev[0][1]} a las {hi_ev[0][0]}." if hi_ev else "")
        ns = soon[0] if soon else None
        story("Ahead: " + (f"{NAME[ns[1]]} reports {dlab(dt.date.fromisoformat(ns[0]))}" if ns else "the week's calendar"),
              "Próximamente: " + (f"{NAME[ns[1]]} reporta el {dlab_es(dt.date.fromisoformat(ns[0]))}" if ns else "el calendario de la semana"), b, be,
              "No new entry on the last session before a report (T−1 rule) except the event play.", "Ninguna entrada nueva en la última sesión antes de un reporte (regla T−1) salvo la jugada del evento.",
              dlab(dt.date.fromisoformat(ns[0])) if ns else "—", f"{ns[1]} report" if ns else "Calendar", f"Reporte de {ns[1]}" if ns else "Calendario",
              "flat", "earn", "Ahead", "Próximamente", [ns[1]] if ns else ["SPY"], "capitol", [("dev-earn" if ns and ns[2]["src"] == "dev" else "nasdaq-earn") if ns else "ff-cal"])
    doc["stories"] = stories

    # ---- sources: keep only the keys cited
    cited = set()
    def walk(x):
        if isinstance(x, str):
            cited.add(x)
        elif isinstance(x, list):
            for y in x:
                walk(y)
        elif isinstance(x, dict):
            for y in x.values():
                walk(y)
    walk({k: v for k, v in doc.items()})
    doc["sources"] = {k: v for k, v in sources.items() if k in cited or k in ("h1", "ctx", "pdata")}
    doc["es"] = ES
    doc["log"] = LOG[-30:]
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    log(f"wrote {OUT}: mode {mode}, {len(stories)} stories, {nheads} headlines, {len(rows)} calendar rows for {clock_day}, {len(doc['earnings'])} earnings, {os.path.getsize(OUT)} bytes")

    # ---- earn_data.json (same shape as news/earn.json)
    E = {"upd": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "src": "nasdaq", "list": {}, "sources": {"nasdaq": sources["nasdaq-earn"]}}
    for s, e in ern.items():
        E["list"][s] = [{"d": e["d"], "t": e["t"], "run": "data", "seen": today.isoformat(), "src": "Nasdaq earnings calendar"}]
    if ern or not os.path.exists(EOUT):
        with open(EOUT, "w", encoding="utf-8") as f:
            json.dump(E, f, ensure_ascii=False, separators=(",", ":"))
        log(f"wrote {EOUT}: {len(ern)} of {len(STOCKS)} stocks with a report date in the next 45 days")
    return 0


if __name__ == "__main__":
    sys.exit(main())
