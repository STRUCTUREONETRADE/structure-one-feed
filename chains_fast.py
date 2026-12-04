"""FAST LIVE CHAINS for the Structure One App (v418 · 4 Dec 2026).

Runs inside the feed's session loop (feed-loop.yml) every 2 minutes and right after each hourly close, so a live chain
is never more than about 3 minutes old, the same way the forming candle is never more than a minute old. The page reads
chains/<SYM>.json from this repo's branch `chains` AND the heps repo's branch `chains`, and shows whichever is newer.

Schwab only (real-time, greeks from Schwab). Without a valid Schwab sign-in it does nothing (exit 3): the heps repo's
Option chains job keeps serving its chains (Schwab or Yahoo) as before. It writes the same per-symbol format the heps job
writes (rows [strike, bid, ask, last, volume, open interest, iv, delta, gamma, theta, vega]) for the expiries nearest
7 / 10 / 14 / 21 DTE inside 7-21 DTE, near the money. It does NOT write the ATM tables or the official opens: those stay
with the heps job (chains/index.json there), which HEPS and the C1 open read.

Calls per run: one chain call per symbol (22), plus one expiry list per symbol once a day (cached in the runner's temp
folder). The access token is shared with the feed's price source (schwab_src.py, cached 30 min). Never prints a secret.
Output folder: $FAST_OUT (default out_fast). Uses chains.py, a verbatim copy of the heps repo's scripts/chains.py.
"""
import json
import os
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import chains as C
from schwab_src import Schwab as Client

OUT = os.environ.get("FAST_OUT", "out_fast")
EXP_CACHE = os.path.join(os.environ.get("RUNNER_TEMP") or "/tmp", "s1_fast_expiries.json")


def expiries(cs, sym, today):
    """The listed expiries, fetched once a day per symbol."""
    try:
        c = json.load(open(EXP_CACHE))
    except Exception:
        c = {}
    if c.get("date") != today:
        c = {"date": today, "e": {}}
    if sym not in c["e"]:
        c["e"][sym] = cs.expiries(sym)
        try:
            json.dump(c, open(EXP_CACHE, "w"))
        except Exception:
            pass
    return c["e"][sym]


def main():
    now = datetime.now(C.NY)
    if not C.in_session(now) and os.environ.get("FORCE") != "1":
        print("fast chains: outside the session")
        return 2
    cl = Client()
    if not cl.login():
        print("fast chains: Schwab", cl.state, "- skipped (the heps chains stay)")
        return 3
    cs = C.Schwab()
    cs.token, cs.state = cl.token, "ok"
    today, ent = now.date(), C.entry_day(now)
    os.makedirs(OUT, exist_ok=True)
    stamp = datetime.now(ZoneInfo("UTC")).isoformat(timespec="seconds")
    asof = now.strftime("%Y-%m-%d %H:%M")
    src_txt = "Charles Schwab Market Data API"
    idx = {"generated": stamp, "asof_et": asof, "entry": ent.isoformat(), "src": "schwab", "source": src_txt,
           "fast": 1, "schwab": "ok", "symbols": {}}
    ok = 0
    t0 = time.time()
    for s in C.SYMS:
        rec = {"sym": s, "generated": stamp, "asof_et": asof, "entry": ent.isoformat(), "src": "schwab",
               "source": src_txt, "fast": 1, "exp": [], "atm": []}
        try:
            tg = C.pick_targets(expiries(cs, s, today.isoformat()), ent)
            if tg:
                spot, mp = cs.chain(s, tg[0]["e"], tg[-1]["e"], 80 if s in C.DAILY else 50)
                rec["spot"] = spot
                lo, hi = (spot * 0.75, spot * 1.25) if spot else (0, 1e12)
                for x in tg:
                    side = mp.get(x["e"])
                    if not side:
                        continue
                    rec["exp"].append({"e": x["e"], "dte": x["dte"], "t": x["t"],
                                       "c": [r[:11] for r in C.near(side["c"], lo, hi)],
                                       "p": [r[:11] for r in C.near(side["p"], lo, hi)]})
            time.sleep(0.25)
        except Exception as e:
            rec["error"] = (type(e).__name__ + ": " + str(e))[:160]
            print(s, "error", rec["error"])
        if rec["exp"]:
            ok += 1
            with open(os.path.join(OUT, s + ".json"), "w") as f:
                json.dump(rec, f, separators=(",", ":"))
        idx["symbols"][s] = {"spot": rec.get("spot"), "exp": [[x["e"], x["dte"], len(x["c"]), len(x["p"])] for x in rec["exp"]],
                             "error": rec.get("error")}
    with open(os.path.join(OUT, "index.json"), "w") as f:
        json.dump(idx, f, separators=(",", ":"))
    print("fast chains:", ok, "of", len(C.SYMS), "symbols in %.0fs" % (time.time() - t0), "· as of", asof, "ET")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
