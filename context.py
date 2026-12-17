# Structure One feed · CONTEXT AND PRE-MARKET QUOTES (Feed 429, 4 Dec 2026 · flat-quote guard Feed 440, 7 Dec 2026 ·
#   stale previous-close fix Feed 461, 16 Dec 2026) → data/context.json
#   Feed 461: on 16 Dec Yahoo's DAILY history for the Asia / Europe indexes, VIX, the dollar index and 10 sector ETFs had no
#   15 Dec row, so the previous close fell back to 14 Dec without notice and was then cached all day: today's % spanned two
#   sessions and data/global.json logged ACTIVE (Asia −1.25, Europe −1.67) for a QUIET day (+0.41 / −0.58). Now the last
#   close of each completed session is also read from the 1-minute bars this script already downloads (regular hours for New
#   York instruments); a session the daily rows lack is taken from them ("pfb": "1m"), such a result is never cached, and a
#   cached close is dropped as soon as the 1-minute bars show a later completed session.
#   Feed 440: on 7 Dec at 7:35–7:38 AM Schwab answered 8 symbols with the previous close stamped with a current time (a flat
#   quote), and DEV's 7:40 News Pulse read them as "no pre-market trade yet". Two guards: (1) when the newest Schwab block
#   repeats the previous close while another block has a different trade from today, that trade is used; (2) a flat quote
#   for a symbol that had a real move in this morning's file within the last 15 minutes keeps that last good quote, marked
#   "hold" with its own time. A symbol that never traded stays flat. Nothing is estimated: a held quote is a real earlier trade.
#   Pre-market (7:00–9:20 AM ET, premarket.yml) and every 5 minutes in the session (the session loop), plus 4:01 and 4:20 PM.
#   - quotes: the 22 symbols' latest trade with its time (pre-market, regular or after hours). Schwab quotes first (read-only
#     market data, same weekly sign-in as the feed), Yahoo 1-minute bars with pre/post hours as the fallback. The previous
#     close is the feed's own last completed daily close (data/h1.json), so % changes match the page.
#   - ctx: index futures, US indexes, VIX, 10-year yield, dollar index, WTI, Brent, natural gas, gold, silver, bitcoin,
#     the 11 SPDR sector ETFs and SMH, and the main Asia / Europe indexes (Yahoo, delayed per exchange rules).
#   - global: the r18 global-session read (Asia = mean session % of Nikkei, KOSPI, Taiwan, Hang Seng; Europe = Euro STOXX 50
#     vs its previous close; ACTIVE when either is 1% or more either way). Advisory data only: nothing here gates a trade.
#   Every figure is copied from a source with its time; a figure that cannot be read is left out, never estimated.
import datetime as dt
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
UTC = dt.timezone.utc
OUT = os.environ.get("CTX_OUT") or "data/context.json"
GLOB = os.environ.get("GLOB_OUT") or "data/global.json"   # Feed 429b · the global-session history (the page's Genie read)   # the session loop writes to its temp folder and copies it in before a commit
U22 = ["AAPL", "AMZN", "GOOG", "META", "MSFT", "NFLX", "NVDA", "TSLA", "AMD", "MU", "AVGO", "INTC", "JPM", "BAC",
       "SPY", "QQQ", "GLD", "SLV", "CVX", "OXY", "XOM", "USO"]
# key: (Yahoo symbol, display name, group, unit, exchange time zone or "fut" / "utc")
CTX = {
    "es": ("ES=F", "S&P 500 futures", "futures", "%", "fut"),
    "nq": ("NQ=F", "Nasdaq-100 futures", "futures", "%", "fut"),
    "ym": ("YM=F", "Dow futures", "futures", "%", "fut"),
    "rty": ("RTY=F", "Russell 2000 futures", "futures", "%", "fut"),
    "spx": ("^GSPC", "S&P 500", "index", "%", "America/New_York"),
    "ndx": ("^NDX", "Nasdaq-100", "index", "%", "America/New_York"),
    "dji": ("^DJI", "Dow", "index", "%", "America/New_York"),
    "rut": ("^RUT", "Russell 2000", "index", "%", "America/New_York"),
    "vix": ("^VIX", "VIX", "vol", "pt", "America/New_York"),
    "y10": ("^TNX", "10-year yield", "rates", "bp", "America/New_York"),
    "dxy": ("DX-Y.NYB", "Dollar index", "fx", "%", "fut"),
    "wti": ("CL=F", "WTI crude", "energy", "%", "fut"),
    "brent": ("BZ=F", "Brent crude", "energy", "%", "fut"),
    "ng": ("NG=F", "Natural gas", "energy", "%", "fut"),
    "gold": ("GC=F", "Gold", "metals", "%", "fut"),
    "silver": ("SI=F", "Silver", "metals", "%", "fut"),
    "btc": ("BTC-USD", "Bitcoin (24h)", "crypto", "%", "utc"),
    "n225": ("^N225", "Nikkei 225", "asia", "%", "Asia/Tokyo"),
    "hsi": ("^HSI", "Hang Seng", "asia", "%", "Asia/Hong_Kong"),
    "sse": ("000001.SS", "Shanghai Composite", "asia", "%", "Asia/Shanghai"),
    "ks11": ("^KS11", "KOSPI", "asia", "%", "Asia/Seoul"),
    "twii": ("^TWII", "Taiwan Weighted", "asia", "%", "Asia/Taipei"),
    "sx5e": ("^STOXX50E", "Euro STOXX 50", "europe", "%", "Europe/Berlin"),
    "dax": ("^GDAXI", "DAX", "europe", "%", "Europe/Berlin"),
    "ftse": ("^FTSE", "FTSE 100", "europe", "%", "Europe/London"),
    "cac": ("^FCHI", "CAC 40", "europe", "%", "Europe/Paris"),
}
SECT = [("XLE", "Energy"), ("XLU", "Utilities"), ("XLP", "Staples"), ("XLF", "Financials"), ("XLRE", "Real estate"),
        ("XLK", "Technology"), ("XLI", "Industrials"), ("XLV", "Health care"), ("XLB", "Materials"),
        ("XLC", "Communication"), ("XLY", "Consumer disc.")]
for s, n in SECT + [("SMH", "Semiconductors (SMH)")]:
    CTX[s.lower()] = (s, n, "sector", "%", "America/New_York")


def et_hm(t):
    return t.astimezone(NY).strftime("%H:%M")


def local_date(t, tz):
    if tz == "fut":   # CME / ICE trading day starts at 6 PM ET the evening before
        return (t.astimezone(NY) + dt.timedelta(hours=6)).date()
    if tz == "utc":
        return t.astimezone(UTC).date()
    return t.astimezone(ZoneInfo(tz)).date()


def _m_closes(m, tz):
    """Feed 461 · last 1-minute close of each local date in the 1-minute bars → {date: close}. New York instruments use regular
    hours only (9:30–16:00 ET), so an after-hours print is never taken for a close."""
    out = {}
    try:
        idx = m.index if m.index.tz is not None else m.index.tz_localize("UTC")
        if tz == "fut":
            loc = idx.tz_convert(NY) + dt.timedelta(hours=6)
        elif tz == "utc":
            loc = idx.tz_convert("UTC")
        else:
            loc = idx.tz_convert(ZoneInfo(tz))
        closes = m["Close"].tolist()
        for t, c in zip(loc, closes):
            if tz == "America/New_York" and not (570 <= t.hour * 60 + t.minute < 960):
                continue
            out[t.date()] = float(c)   # bars are in time order: the last one of each date wins
    except Exception:
        return {}
    return out


def _prev_rows(tk, ld, today, mcl=None):
    """Previous close before the local date ld (and its date), plus the % change of the last session completed before
    today's New York date (dc, dd: what the pre-market reads as "yesterday").
    Feed 461: completed sessions that the daily rows lack are added from the 1-minute closes (mcl), marked pfb = "1m"."""
    d = tk.history(period="15d", interval="1d", auto_adjust=False).dropna(subset=["Close"])
    rows = [(idx.date(), float(r["Close"])) for idx, r in d.iterrows()]
    fbd = set()
    if mcl:
        last = rows[-1][0] if rows else None
        for md in sorted(mcl):
            if md < ld and (last is None or md > last) and mcl[md] > 0:
                rows.append((md, mcl[md]))
                fbd.add(md)
    before = [r for r in rows if r[0] < ld]
    if not before:
        return None
    done = [r for r in rows if r[0] < today]
    dc = round((done[-1][1] / done[-2][1] - 1) * 100, 2) if len(done) >= 2 and done[-2][1] > 0 else None
    out = {"prev": before[-1][1], "pd": before[-1][0].isoformat(), "dc": dc, "dd": done[-1][0].isoformat() if done else None}
    if before[-1][0] in fbd or (done and done[-1][0] in fbd):
        out["pfb"] = "1m"
    return out


def yahoo_ctx(log, cache):
    """{key: {...}} from Yahoo: last 1-minute bar (pre/post included) and the previous session's close.
    The daily part (previous close, last completed session's % change) is read once per local date and kept in the file."""
    import yfinance as yf
    out, keep = {}, {}
    for key, (sym, name, grp, unit, tz) in CTX.items():
        try:
            tk = yf.Ticker(sym)
            m = tk.history(period="5d", interval="1m", prepost=True, auto_adjust=False).dropna(subset=["Close"])
            if m.empty:
                log.append(f"ctx {sym}: no data")
                continue
            t = m.index[-1].to_pydatetime()
            t = t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
            p = float(m["Close"].iloc[-1])
            ld = local_date(t, tz).isoformat()
            today = dt.datetime.now(NY).date()
            if tz == "utc":   # bitcoin trades around the clock: 24-hour change from the 1-minute bars
                back = m[m.index <= (m.index[-1] - dt.timedelta(hours=24))]
                if back.empty:
                    log.append(f"ctx {sym}: no 24h reference")
                    continue
                prev = float(back["Close"].iloc[-1])
                out[key] = {"n": name, "g": grp, "y": sym, "p": round(p, 2), "prev": round(prev, 2), "c": round((p / prev - 1) * 100, 2),
                            "u": unit, "pct": round((p / prev - 1) * 100, 2), "t": et_hm(t), "ts": t.strftime("%Y-%m-%dT%H:%MZ"),
                            "d": ld, "pd": "24h", "src": "yahoo"}
                continue
            mcl = _m_closes(m, tz)   # Feed 461 · completed sessions seen in the 1-minute bars
            lmd = max([x for x in mcl if x < local_date(t, tz)], default=None)
            ck = cache.get(key) or {}
            pv = ck if (ck.get("ld") == ld and ck.get("today") == today.isoformat() and not ck.get("pfb")
                        and not (lmd and ck.get("pd") and ck["pd"] < lmd.isoformat())) else None
            if not pv:
                pv = _prev_rows(tk, local_date(t, tz), today, mcl)
                if pv:
                    pv["ld"], pv["today"] = ld, today.isoformat()
                    if pv.get("pfb"):
                        log.append(f"ctx {sym}: previous close {pv['pd']} from 1-minute bars (daily row missing)")
            if not pv or not pv["prev"] > 0:
                log.append(f"ctx {sym}: no previous close")
                continue
            keep[key] = pv
            prev = pv["prev"]
            c = round((p - prev) * 100, 1) if unit == "bp" else (round(p - prev, 2) if unit == "pt" else round((p / prev - 1) * 100, 2))
            out[key] = {"n": name, "g": grp, "y": sym, "p": round(p, 4), "prev": round(prev, 4), "c": c, "u": unit,
                        "pct": round((p / prev - 1) * 100, 2), "t": et_hm(t), "ts": t.strftime("%Y-%m-%dT%H:%MZ"),
                        "d": ld, "pd": pv["pd"], "src": "yahoo", **({"pfb": "1m"} if pv.get("pfb") else {})}
        except Exception as e:  # one symbol never stops the rest
            log.append(f"ctx {sym}: {type(e).__name__}")
    return out, keep


def feed_prev(today):
    """The 22 symbols' last completed daily close BEFORE today from the feed (data/h1.json) → {SYM: (date, close)}."""
    try:
        J = json.load(open("data/h1.json"))
        out = {}
        for s, rows in (J.get("daily") or {}).items():
            b = [r for r in rows if str(r[0])[:10] < today]
            if b:
                out[s] = (str(b[-1][0])[:10], float(b[-1][4]))
        return out
    except Exception:
        return {}


def _age_min(now, hm):
    """Minutes from an 'HH:MM' ET time today to now (negative or unreadable → large)."""
    try:
        h, m = (int(x) for x in hm.split(":"))
        d = (now.hour * 60 + now.minute) - (h * 60 + m)
        return d if d >= 0 else 999
    except Exception:
        return 999


def schwab_quotes(log):
    try:
        import schwab_src
        cl, state = schwab_src.client()
        if not cl:
            log.append(f"schwab quotes: {state}")
            return {}, state
        js = cl.get("/marketdata/v1/quotes", symbols=",".join(U22), fields="quote,regular,extended", indicative="false")
    except Exception as e:
        log.append(f"schwab quotes: {type(e).__name__}")
        return {}, "error"
    out = {}
    for s in U22:
        q = js.get(s) or {}
        cands = []
        for blk, pk, tk in (("extended", "lastPrice", "tradeTime"), ("quote", "lastPrice", "tradeTime"),
                            ("regular", "regularMarketLastPrice", "regularMarketTradeTime")):
            b = q.get(blk) or {}
            if b.get(pk) and b.get(tk):
                cands.append((int(b[tk]), float(b[pk]), blk))
        if cands:
            ms, p, blk = max(cands)
            pc = (q.get("quote") or {}).get("closePrice")   # Feed 440 · guard 1: the newest block only repeats the previous close
            if pc and abs(p - float(pc)) < 0.005:
                day = dt.datetime.fromtimestamp(ms / 1000, UTC).astimezone(NY).date()
                alt = [c for c in cands if abs(c[1] - float(pc)) >= 0.005
                       and dt.datetime.fromtimestamp(c[0] / 1000, UTC).astimezone(NY).date() == day]
                if alt:
                    ms, p, blk = max(alt)
            out[s] = (dt.datetime.fromtimestamp(ms / 1000, UTC), p, "schwab")
    return out, "ok"


def yahoo_quotes(syms, log):
    import yfinance as yf
    out = {}
    for s in syms:
        try:
            m = yf.Ticker(s).history(period="2d", interval="1m", prepost=True, auto_adjust=False).dropna(subset=["Close"])
            if m.empty:
                continue
            t = m.index[-1].to_pydatetime()
            t = t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
            out[s] = (t, float(m["Close"].iloc[-1]), "yahoo")
        except Exception as e:
            log.append(f"yahoo quote {s}: {type(e).__name__}")
    return out


def session(now):
    h = now.hour * 60 + now.minute
    if now.weekday() >= 5:
        return "closed"
    return "pre" if 240 <= h < 570 else "regular" if h < 960 else "post" if h < 1200 else "closed"


def update_global(now, a, e):
    """Feed 429b · keep data/global.json: today's [Asia, Europe] is set before the 9:30 AM ET open (updated on every pre-market
    run) and, if the pre-market job did not run, once by the first session run; after that it never changes. Weekends and
    holidays are skipped (no US session)."""
    if now.weekday() >= 5 or (a is None and e is None):
        return "unchanged"
    d = now.date().isoformat()
    try:
        G = None
        for f in (GLOB, "data/global.json"):
            try:
                G = json.load(open(f))
                break
            except Exception:
                continue
        if not G or not isinstance(G.get("days"), dict):
            return "missing"
        pre = session(now) == "pre"
        if not pre and d in G["days"]:
            return "kept"
        if session(now) not in ("pre", "regular"):
            return "unchanged"
        G["days"][d] = [a, e]
        G["upd"] = dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp = GLOB + ".tmp"
        with open(tmp, "w") as f:
            json.dump(G, f, separators=(",", ":"))
        os.replace(tmp, GLOB)
        return f"{d} set {a} / {e}"
    except Exception as ex:
        return f"error {type(ex).__name__}"


def main():
    now = dt.datetime.now(NY)
    log = []
    old = {}
    for f in (OUT, "data/context.json"):
        try:
            old = json.load(open(f))
            break
        except Exception:
            continue
    ctx, keep = yahoo_ctx(log, old.get("prevs") or {})
    fp = feed_prev(now.date().isoformat())
    sq, sstate = schwab_quotes(log)
    miss = [s for s in U22 if s not in sq]
    yq = yahoo_quotes(miss, log) if miss else {}
    today = now.date()
    quotes = {}
    for s in U22:
        v = sq.get(s) or yq.get(s)
        if not v or s not in fp:
            continue
        t, p, src = v
        pdte, prev = fp[s]
        if t.astimezone(NY).date() != today:
            continue   # only a trade from today (pre-market, regular or after hours), against the previous session's close
        quotes[s] = {"p": round(p, 4), "prev": prev, "pd": pdte, "c": round((p / prev - 1) * 100, 2), "t": et_hm(t), "src": src}
        # Feed 440 · guard 2: a flat quote right after a real move keeps the last good quote (15 minutes at most)
        oq = (old.get("quotes") or {}).get(s) if old.get("date") == today.isoformat() else None
        if (abs(p - prev) < 0.005 and oq and oq.get("prev") == prev and abs(oq.get("p", prev) - prev) >= 0.005
                and oq.get("t") and _age_min(now, oq.get("ht") or oq["t"]) <= 15):
            quotes[s] = dict(oq, hold=1, ht=oq.get("ht") or oq["t"])
            log.append(f"hold {s}: flat quote {et_hm(t)} · kept {quotes[s]['ht']}")
    # sectors: today's move while the session runs or after it; in the pre-market the last completed session's move
    live = session(now) in ("regular", "post") or (session(now) == "closed" and now.weekday() < 5 and now.hour >= 20)
    sectors = {"basis": "today" if live else "last session", "rows": sorted(
        [[n, (ctx[s.lower()]["c"] if live else keep[s.lower()]["dc"]), s] for s, n in SECT
         if s.lower() in ctx and (live or keep[s.lower()].get("dc") is not None)], key=lambda r: -r[1])}
    if not live and SECT[0][0].lower() in keep:
        sectors["date"] = keep[SECT[0][0].lower()]["dd"]
    asia = [ctx[k]["pct"] for k in ("n225", "ks11", "twii", "hsi") if k in ctx and ctx[k]["d"] == today.isoformat()]
    eu = ctx.get("sx5e") if ("sx5e" in ctx and ctx["sx5e"]["d"] == today.isoformat()) else None
    a = round(sum(asia) / len(asia), 2) if len(asia) >= 3 else None
    e = eu["pct"] if eu else None
    glob = {"asia": a, "asiaN": len(asia), "eu": e, "euT": eu["t"] if eu else None,
            "active": (abs(a) >= 1 if a is not None else False) or (abs(e) >= 1 if e is not None else False)
            if (a is not None or e is not None) else None,
            "rule": "ACTIVE when the Asia mean (Nikkei, KOSPI, Taiwan, Hang Seng) or the Euro STOXX 50 moved 1% or more; "
                    "r18 study: triggers won 57.6% on active days vs 48.8% on the others (22 months, advisory)"}
    J = {"generated": dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"), "at": now.strftime("%H:%M"),
         "date": today.isoformat(), "tz": "America/New_York", "session": session(now),
         "note": "Feed 429 context file: 22 quotes (Schwab, Yahoo fallback; % vs the feed's last daily close), market context "
                 "and sector ETFs (Yahoo), and the global-session read. Copied figures only.",
         "schwab": sstate, "quotes": quotes, "ctx": ctx, "sectors": sectors, "global": glob,
         "prevs": keep, "log": log[:40]}
    tmp = OUT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(J, f, separators=(",", ":"))
    os.replace(tmp, OUT)
    gl = update_global(now, a, e)
    print(f"context {now:%H:%M} ET · quotes {len(quotes)}/22 (schwab {sum(1 for v in quotes.values() if v['src']=='schwab')}) "
          f"· ctx {len(ctx)}/{len(CTX)} · sectors {len(sectors['rows'])}/11 ({sectors['basis']}) · global asia {a} eu {e} active {glob['active']} "
          f"· notes {len(log)} · global.json {gl}")


if __name__ == "__main__":
    main()
    sys.exit(0)
