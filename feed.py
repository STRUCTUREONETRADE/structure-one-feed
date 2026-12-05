# Structure One feed.
#   data/h1.json          latest quotes + recent candles (read every hour by the website sync)
#   data/chart/<SYM>.json chart history per symbol: 1-hour (C1 = 10:00 = 9:30-10:00 ... C7 = 16:00),
#                         daily and monthly candles, with enough extra history for MA200
#   data/hist/<SYM>.json  the growing store of 1-hour candles (Yahoo only serves 60 days of 30-minute data,
#                         so the store keeps everything already collected; Twelve Data back-fills 12 months
#                         when the TWELVEDATA_API_KEY secret is set)
#   data/m15/<SYM>.json   the growing store of 15-minute candles (regular hours, labelled by CLOSE time:
#                         09:45 ... 16:00). Yahoo serves only the last 60 days, so the store keeps everything
#                         collected from the first run on. The chart file carries the last 5 sessions of them
#                         ("m15") for the website's 15-minute timing read.
#   data/live.json        (v386) small copy for the website's direct read: the last 40 completed 1-hour candles and the
#                         quote per symbol, written with h1.json. The page reads it through GitHub right after each close.
#   data/src_check.json   (v386, FEED_SRC = shadow or schwab) Schwab vs Yahoo, each completed 1-hour candle of the last
#                         10 sessions: the largest price difference (%) and the volume ratio (Schwab / Yahoo).
# Feed 434 (5 Dec 2026) · VOLUME GUARD: Yahoo stays the volume source, but a 30-minute bar whose Yahoo volume is more than
#   3x off the symbol's usual Yahoo/Schwab ratio takes Schwab's volume x that ratio (listed in h1.json src.vol_fixed); stored
#   candles older than the Schwab window are no longer overwritten by Yahoo's re-serves.
# Source (v386): the repo variable FEED_SRC. "yahoo" or unset = Yahoo only (as before). "shadow" = Yahoo still feeds every file,
#   Schwab is read alongside and compared (data/src_check.json). "schwab" = for the last 10 sessions of 30-minute bars the PRICES
#   (open, high, low, close) come from Schwab and the VOLUME stays Yahoo's (2 Dec 2026 check against the Massive history the
#   22-month ranks were built on: Schwab prices sit closer to it; Yahoo's volume flips the engine's same-hour volume test half as
#   often). Yahoo fills any symbol Schwab misses, and everything older; daily, monthly and the 15-minute store stay Yahoo.
import json
import os
import time
import urllib.parse
import urllib.request

import pandas as pd
import yfinance as yf

import schwab_src

SYMS = "AAPL NFLX NVDA SPY AMD AMZN AVGO BAC CVX GLD GOOG INTC JPM META MSFT MU OXY QQQ SLV TSLA USO XOM".split()
ET = "America/New_York"
now = pd.Timestamp.now(tz=ET)
today = now.strftime("%Y-%m-%d")
TD_KEY = os.environ.get("TWELVEDATA_API_KEY", "").strip()
H1_KEEP = 1764 + 200      # about 12 months of 1-hour candles plus MA200 warm-up
D_KEEP = 252 + 200        # 12 months of sessions plus MA200 warm-up
M_KEEP = 260              # monthly candles (MA200 needs 200 months)
os.makedirs("data/chart", exist_ok=True)
os.makedirs("data/hist", exist_ok=True)
os.makedirs("data/m15", exist_ok=True)
M15_SESSIONS = 5          # sessions of 15-minute candles copied into data/chart/<SYM>.json


def one(df, s):
    d = df[s] if isinstance(df.columns, pd.MultiIndex) else df
    d = d.dropna(subset=["Close"]).copy()
    d["Volume"] = d["Volume"].fillna(0)
    return d


def row(label, r):
    return [label, round(float(r.Open), 2), round(float(r.High), 2), round(float(r.Low), 2),
            round(float(r.Close), 2), int(r.Volume)]


def fresh(s, kind):
    """Yahoo sometimes drops one symbol from a batch; fetch it alone once more."""
    if kind == "m30":
        return yf.download(s, period="60d", interval="30m", group_by="ticker", auto_adjust=False,
                           prepost=False, progress=False)
    if kind == "m15":
        return yf.download(s, period="60d", interval="15m", group_by="ticker", auto_adjust=False,
                           prepost=False, progress=False)
    return yf.download(s, period="max", interval="1d", group_by="ticker", auto_adjust=False, progress=False)


def get(df, s, kind):
    try:
        d = one(df, s)
    except Exception:
        d = pd.DataFrame()
    if d.empty:
        d = one(fresh(s, kind), s)
    return d


def to_hours(d):
    """30-minute bars (tz-aware, start-stamped) -> S1 hourly candles keyed by close time."""
    close_at = (d.index + pd.Timedelta(minutes=30)).ceil("h")
    return d.groupby(close_at).agg(Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"),
                                   Close=("Close", "last"), Volume=("Volume", "sum"))


def twelvedata_30m(s):
    """About 12 months of 30-minute bars from Twelve Data (one request, regular hours, ET)."""
    q = urllib.parse.urlencode({"symbol": s, "interval": "30min", "outputsize": 5000,
                                "timezone": ET, "order": "ASC", "apikey": TD_KEY})
    with urllib.request.urlopen("https://api.twelvedata.com/time_series?" + q, timeout=60) as r:
        js = json.load(r)
    if js.get("status") != "ok":
        raise RuntimeError(js.get("message", "Twelve Data error"))
    df = pd.DataFrame(js["values"])
    df.index = pd.to_datetime(df["datetime"]).dt.tz_localize(ET)
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
    df = df[["Open", "High", "Low", "Close", "Volume"]].astype(float)
    df = df[(df.index.time >= pd.Timestamp("09:30").time()) & (df.index.time < pd.Timestamp("16:00").time())]
    return df


m30 = yf.download(SYMS, period="60d", interval="30m", group_by="ticker",
                  auto_adjust=False, prepost=False, progress=False, threads=True)
day = yf.download(SYMS, period="max", interval="1d", group_by="ticker",
                  auto_adjust=False, progress=False, threads=True)
try:
    m15 = yf.download(SYMS, period="60d", interval="15m", group_by="ticker",
                      auto_adjust=False, prepost=False, progress=False, threads=True)
except Exception as e:  # the 15-minute store must never stop the hourly feed
    m15 = pd.DataFrame()
    print("15-minute download failed:", e)


SRC_MODE = schwab_src.mode()
SW, SW_STATE = schwab_src.client()
SW_DAYS = 10                 # sessions of Schwab 30-minute bars used / compared
sw_start = (now - pd.Timedelta(days=16)).normalize()


def sw_m30(s):
    """Schwab 30-minute bars for about the last 10 sessions, or None."""
    if SW is None:
        return None
    try:
        d = SW.bars(s, 30, sw_start, now)
        days = sorted(set(d.index.strftime("%Y-%m-%d")))[-SW_DAYS:]
        d = d[d.index.strftime("%Y-%m-%d").isin(days)]
        return d if not d.empty else None
    except Exception as e:
        out_sw_err[s] = str(e)[:160]
        return None


out_sw_err = {}
chk_path = "data/src_check.json"
chk = {}
if SRC_MODE != "yahoo":
    try:
        chk = json.load(open(chk_path)).get("symbols", {})
    except Exception:
        chk = {}


def compare(s, yh, sh):
    """Per completed 1-hour candle both sources have: [label, largest O/H/L/C difference %, volume ratio Schwab/Yahoo]."""
    keep = {x[0]: x for x in chk.get(s, [])}
    for t in sh.index:
        if t > now or t not in yh.index:
            continue
        y, w = yh.loc[t], sh.loc[t]
        try:
            px = max(abs(float(w[c]) / float(y[c]) - 1) for c in ("Open", "High", "Low", "Close")) * 100
        except ZeroDivisionError:
            continue
        vr = round(float(w.Volume) / float(y.Volume), 3) if float(y.Volume) > 0 else None
        lab = t.strftime("%Y-%m-%d %H:%M")
        keep[lab] = [lab, round(px, 3), vr]
    days = sorted({k[:10] for k in keep})[-SW_DAYS:]
    chk[s] = [keep[k] for k in sorted(keep) if k[:10] in days]


def store_m15(s):
    """Grow data/m15/<SYM>.json with completed regular-hours 15-minute candles; return the last sessions."""
    d = get(m15, s, "m15")
    d.index = d.index.tz_convert(ET)
    d = d[(d.index.time >= pd.Timestamp("09:30").time()) & (d.index.time < pd.Timestamp("16:00").time())]
    mp = f"data/m15/{s}.json"
    st = json.load(open(mp)) if os.path.exists(mp) else {"sym": s, "m15": []}
    keep = {x[0]: x for x in st["m15"]}
    for t, r in d.iterrows():
        close_t = t + pd.Timedelta(minutes=15)
        if close_t <= now:  # completed candles only
            lab = close_t.strftime("%Y-%m-%d %H:%M")
            keep[lab] = row(lab, r)
    st["m15"] = [keep[k] for k in sorted(keep)]
    st["generated"] = now.tz_convert("UTC").isoformat(timespec="seconds")
    st["note"] = "15-minute candles, regular hours, labelled by close time (09:45 ... 16:00); completed candles only"
    json.dump(st, open(mp, "w"), separators=(",", ":"))
    days = sorted({x[0][:10] for x in st["m15"]})[-M15_SESSIONS:]
    return [x for x in st["m15"] if x[0][:10] in days]


out = {"generated": now.tz_convert("UTC").isoformat(timespec="seconds"), "tz": ET,
       "note": "h1 = completed 1-hour candles labelled by CLOSE time (10:00 = C1 ... 16:00 = C7); "
               "forming = the hour still in progress; daily = completed sessions (last 260); "
               "monthly = month candles built from completed sessions, labelled YYYY-MM (the last one is the month in progress); "
               "quote = close of the last completed 1-hour candle (t = its close time); full chart history per symbol is in data/chart/<SYM>.json",
       "h1": {}, "forming": {}, "daily": {}, "monthly": {}, "quote": {},
       "src": {"mode": SRC_MODE, "schwab": SW_STATE, "h1": {}}}
td_used = 0
for s in SYMS:
    try:
        d = get(m30, s, "m30")
        d.index = d.index.tz_convert(ET)
        sw = sw_m30(s) if SRC_MODE != "yahoo" else None
        used = "yahoo"
        yd = d
        if sw is not None and SRC_MODE == "schwab":
            # Schwab prices replace Yahoo's from Schwab's first bar on, with Yahoo's volume for the same bar.
            # A Schwab bar Yahoo does not have is dropped (Yahoo knows the session: half days end at 13:00); counted in src.dropped
            sp = sw[sw.index.isin(d.index)].copy()
            miss = len(sw) - len(sp)
            # Feed 434 · volume guard: Yahoo's volume unless it is off by more than 3x the usual Yahoo/Schwab ratio
            gv, fixed, vmed = schwab_src.guard_volume(d["Volume"].reindex(sp.index), sp["Volume"])
            sp["Volume"] = gv
            if fixed:
                out["src"].setdefault("vol_fixed", {})[s] = {"n": len(fixed), "ratio": vmed,
                                                            "bars": [t.strftime("%Y-%m-%d %H:%M") for t in fixed][-12:]}
            if miss:
                out["src"].setdefault("dropped", {})[s] = miss
            if len(sp):
                d = pd.concat([d[d.index < sp.index[0]][["Open", "High", "Low", "Close", "Volume"]], sp])
                used = "schwab"
        g = to_hours(d)
        if sw is not None:
            try:
                compare(s, to_hours(yd), to_hours(sw))
            except Exception as e:
                out_sw_err[s] = "compare: " + str(e)[:140]
        out["src"]["h1"][s] = used
        rows = [(t, row(t.strftime("%Y-%m-%d %H:%M"), r)) for t, r in g.iterrows()]
        recent = [x for t, x in rows if t <= now]
        if rows and rows[-1][0] > now:
            out["forming"][s] = rows[-1][1]

        # grow the 1-hour store: older candles stay, the latest 60 days come from Yahoo
        hp = f"data/hist/{s}.json"
        hist = json.load(open(hp)) if os.path.exists(hp) else {"h1": [], "backfilled": False}
        keep = {x[0]: x for x in hist["h1"]}
        if TD_KEY and not hist.get("backfilled"):
            try:
                if td_used:
                    time.sleep(9)  # free plan: 8 requests a minute
                td_used += 1
                tg = to_hours(twelvedata_30m(s))
                for t, r in tg.iterrows():
                    if t <= now:
                        keep[t.strftime("%Y-%m-%d %H:%M")] = row(t.strftime("%Y-%m-%d %H:%M"), r)
                hist["backfilled"] = True
            except Exception as e:
                out.setdefault("td_errors", {})[s] = str(e)[:200]
        # Feed 434 · with Schwab prices, a stored candle older than this run's Schwab window keeps its stored values
        # (it was checked against Schwab while it was inside the window; Yahoo's later re-serves must not undo that)
        swfirst = None
        if used == "schwab":
            try:
                swfirst = to_hours(sp).index[0].strftime("%Y-%m-%d %H:%M")
            except Exception:
                swfirst = None
        for x in recent:
            if swfirst and x[0] < swfirst and x[0] in keep:
                continue
            keep[x[0]] = x
        if swfirst:
            recent = [keep.get(x[0], x) for x in recent]
        # v386 fix: remove candles after a half day's 13:00 close (Schwab after-hours bars saved on 2 Dec 2026)
        for lab in [k for k in keep if k[:10] in schwab_src.EARLY and k[11:16] > "13:00"]:
            del keep[lab]
        hist["h1"] = [keep[k] for k in sorted(keep)][-H1_KEEP:]
        json.dump(hist, open(hp, "w"), separators=(",", ":"))
        out["h1"][s] = recent

        dd = get(day, s, "d")
        dd.index = pd.to_datetime(dd.index).strftime("%Y-%m-%d")
        done_day = [row(i, r) for i, r in dd.iterrows()
                    if i < today or (i == today and now.hour * 60 + now.minute >= 16 * 60 + 15)]
        out["daily"][s] = done_day[-260:]
        months = []
        if done_day:
            md = pd.DataFrame(done_day, columns=["d", "Open", "High", "Low", "Close", "Volume"])
            md.index = pd.to_datetime(md["d"])
            mo = md.resample("MS").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last",
                                        "Volume": "sum"}).dropna()
            months = [row(t.strftime("%Y-%m"), r) for t, r in mo.iterrows()]
        out["monthly"][s] = months[-121:]

        try:
            recent15 = store_m15(s)
        except Exception as e:  # never let the 15-minute store stop the chart file
            recent15 = []
            out.setdefault("m15_errors", {})[s] = str(e)[:200]
        json.dump({"sym": s, "generated": out["generated"], "h1": hist["h1"], "d": done_day[-D_KEEP:],
                   "m": months[-M_KEEP:], "m15": recent15}, open(f"data/chart/{s}.json", "w"), separators=(",", ":"))

        # the quote is the close of the last COMPLETED 1-hour candle (C1 10:00 ... C7 16:00)
        lastc = recent[-1] if recent else None
        if lastc is None:
            raise RuntimeError("no completed 1-hour candle")
        p = lastc[4]
        qd = lastc[0][:10]
        prev = [x for x in done_day if x[0] < qd]
        q = {"p": p, "d": qd, "t": lastc[0][11:16]}
        if prev:
            q["prev"] = prev[-1][4]
            q["c"] = round((p / prev[-1][4] - 1) * 100, 2)
        out["quote"][s] = q
    except Exception as e:  # one bad symbol must not stop the others
        out.setdefault("errors", {})[s] = str(e)[:200]

if out_sw_err:
    out["src"]["errors"] = out_sw_err
with open("data/h1.json", "w") as f:
    json.dump(out, f, separators=(",", ":"))

# v386 · the small file the website reads directly through GitHub right after each close
spy = out["h1"].get("SPY") or []
live = {"generated": out["generated"], "tz": ET,
        "note": "the last 40 completed 1-hour candles (labelled by CLOSE time) and the quote per symbol, copied from h1.json",
        "last": spy[-1][0] if spy else None, "src": out["src"],
        "h1": {s: r[-40:] for s, r in out["h1"].items()}, "quote": out["quote"]}
if out.get("errors"):
    live["errors"] = out["errors"]
with open("data/live.json", "w") as f:
    json.dump(live, f, separators=(",", ":"))

if SRC_MODE != "yahoo" and chk:
    allr = [r for v in chk.values() for r in v]
    vr = sorted(r[2] for r in allr if r[2])
    summ = {"candles": len(allr), "max_px_diff_pct": max((r[1] for r in allr), default=None),
            "share_over_0_05pct": round(sum(1 for r in allr if r[1] > 0.05) / len(allr), 3) if allr else None,
            "vol_ratio_median": vr[len(vr) // 2] if vr else None,
            "vol_ratio_p10_p90": [vr[len(vr) // 10], vr[(len(vr) * 9) // 10]] if len(vr) >= 10 else None}
    vf = out["src"].get("vol_fixed", {})   # Feed 434 · the volume guard's replacements, for the pipeline health check
    summ["vol_fixed"] = {"symbols": len(vf), "bars": sum(v["n"] for v in vf.values()),
                         "last": max((b for v in vf.values() for b in v["bars"]), default=None),
                         "worst": max(vf, key=lambda k: vf[k]["n"]) if vf else None}
    json.dump({"generated": out["generated"], "mode": SRC_MODE, "schwab": SW_STATE, "summary": summ,
               "note": "per symbol: [1-hour candle (close time), largest O/H/L/C difference Schwab vs Yahoo in %, "
                       "volume ratio Schwab / Yahoo]; last 10 sessions",
               "symbols": chk}, open(chk_path, "w"), separators=(",", ":"))
print("ok", len(out["h1"]), "symbols · source", SRC_MODE, "· schwab", SW_STATE,
      (SW.calls if SW else 0), "calls", out.get("errors", ""), out.get("td_errors", ""), out_sw_err or "")
