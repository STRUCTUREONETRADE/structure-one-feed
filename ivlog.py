"""Feed 434 · daily ATM implied volatility per symbol -> data/ivhist.json (study r19, 5 Dec 2026).

c14: from today's Schwab chains (branch 'chains', saved by the session loop), the at-the-money IV interpolated to 14 days
     (the middle of the 7-21 DTE band), mean of the call and the put, in % - logged by the after-close feed run, one value a day.
m30: the two-year backfill from Massive monthly ATM option closes (~30 DTE, solved with Black-Scholes; r19 build_iv.py),
     kept separately because a 30-day IV runs below a 14-day one in stress.
Data only: the page does not read it; r19 found dynamic (own-history) IV bands no better than the static ones, so the file
exists to re-test with more data. Missing values stay missing; nothing is estimated.
"""
import json, os, subprocess, sys
from datetime import datetime
from zoneinfo import ZoneInfo

OUT = "data/ivhist.json"
U22 = ["SPY", "QQQ", "AAPL", "AMZN", "GOOG", "META", "MSFT", "NFLX", "NVDA", "TSLA", "AMD", "MU", "AVGO", "INTC",
       "JPM", "BAC", "GLD", "SLV", "CVX", "OXY", "XOM", "USO"]


def chain(sym):
    try:
        return json.loads(subprocess.run(["git", "show", "origin/chains:chains/%s.json" % sym], capture_output=True,
                                         text=True, check=True).stdout)
    except Exception:
        return None


def atm_iv(rows, spot):
    """IV at the spot from the two strikes around it (rows: [strike, bid, ask, last, vol, oi, iv, ...]); None if missing"""
    r = sorted((x[0], x[6]) for x in rows if len(x) > 6 and x[6] and x[6] > 0.01)
    lo = [x for x in r if x[0] <= spot]
    hi = [x for x in r if x[0] >= spot]
    if not lo or not hi:
        return None
    (k0, v0), (k1, v1) = lo[-1], hi[0]
    if k1 == k0:
        return v0
    if (k1 - k0) / spot > 0.06:
        return None
    return v0 + (v1 - v0) * (spot - k0) / (k1 - k0)


def iv14(C):
    spot = C.get("spot")
    pts = []
    for e in C.get("exp") or []:
        ivs = [v for v in (atm_iv(e.get("c") or [], spot), atm_iv(e.get("p") or [], spot)) if v]
        if ivs and e.get("dte", 0) >= 3:
            pts.append((e["dte"], sum(ivs) / len(ivs)))
    if not pts:
        return None
    pts.sort()
    lo = [p for p in pts if p[0] <= 14]
    hi = [p for p in pts if p[0] >= 14]
    if lo and hi and hi[0][0] != lo[-1][0]:
        (d0, v0), (d1, v1) = lo[-1], hi[0]
        v = v0 + (v1 - v0) * (14 - d0) / (d1 - d0)
    else:
        v = min(pts, key=lambda p: abs(p[0] - 14))[1]
    return round(v * 100, 2)


def main():
    now = datetime.now(ZoneInfo("America/New_York"))
    today = os.environ.get("IVLOG_DATE") or now.strftime("%Y-%m-%d")
    try:
        J = json.load(open(OUT))
    except Exception:
        J = {}
    J.setdefault("c14", {})
    n = 0
    for s in U22:
        C = chain(s)
        if not C or not str(C.get("asof_et", "")).startswith(today) or str(C.get("asof_et", ""))[11:16] < "15:30":
            continue
        v = iv14(C)
        if v:
            J["c14"].setdefault(s, {})[today] = v
            n += 1
    J["generated"] = now.isoformat(timespec="seconds")
    J["note"] = ("c14: Schwab chains, ATM IV at 14 days (call/put mean, %), one value per day after the close; "
                 "m30: Massive monthly ATM ~30 DTE backfill (r19). Data only; the page does not read it.")
    if n or not os.path.exists(OUT):
        with open(OUT, "w") as f:
            json.dump(J, f, separators=(",", ":"))
    print("ivlog", today, "symbols", n)


if __name__ == "__main__":
    main()
