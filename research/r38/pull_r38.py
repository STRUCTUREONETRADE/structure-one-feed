"""STUDY r38 - REAL OPTION PRICES FOR THE EXIT REPLAY (17 Dec 2026) - read-only on Massive - commits nothing.
For each of the 2,537 trades of study r34 (v446 engine replay, confirmed entries, one position per symbol, Feb 2025 - Dec 2026):
  expiry  = the first Friday at least 14 days after the entry (Thursday when that Friday is a market holiday)
  strike  = the listed strike whose Black-Scholes delta (the day's 30-day ATM IV from study r19) is nearest 0.75
  bars    = the contract's 1-hour bars from the entry day to 7 calendar days later (14 closes need 2 sessions)
One contract lookup per symbol and expiry (both sides), one bar call per trade: about 4,000 calls at the free plan's
5 a minute. Runs until DEADLINE seconds, keeps what it has in research/r38/out (restored and saved by the workflow's cache),
so the next run continues. Rev 3 (17 Dec): NFLX split 10-for-1 on 2025-11-17, so its earlier trades search the real
(pre-split) strikes at 10x the adjusted price; returns are in % so nothing else changes. Rev 2 (17 Dec): a lookup that failed or was refused is not counted as done; the next run asks again.
The key comes from MASSIVE_KEY (a GitHub secret) and is never printed or written."""
import json, math, os, sys, time, urllib.parse, urllib.request, urllib.error
from datetime import date, datetime, timedelta, timezone
from statistics import NormalDist

KEY = os.environ.get("MASSIVE_KEY", "")
if not KEY:
    sys.exit("MASSIVE_KEY is not set")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out"); os.makedirs(OUT + "/ref", exist_ok=True); os.makedirs(OUT + "/bars", exist_ok=True)
DEADLINE = time.time() + float(sys.argv[1]) if len(sys.argv) > 1 else None
GAP = 12.5
SPLITS = {"NFLX": ("2025-11-17", 10)}   # rev 3: trading date of the split, ratio (hist prices are split-adjusted)
TARGET = 0.75
R = 0.04
N = NormalDist()
_last = [0.0]
stats = {"calls": 0, "http_errors": 0}


def factor(sym, day):
    sp = SPLITS.get(sym)
    return sp[1] if sp and day < sp[0] else 1


def transient(status):
    """Rev 2: a lookup that failed for a passing reason (no answer, a server error, ERROR) is asked again by the next run.
    An answer (OK, DELAYED) or a refusal that will not change (an HTTP 4xx) is final."""
    st = str(status or "")
    return st in ("", "None", "FAILED", "ERROR", "HTTP_429") or st.startswith("HTTP_5")


def saved_ok(fn, fx=1):
    """A saved trade counts as done only when its lookups did not fail for a passing reason (and, rev 3, used the split factor)."""
    if not os.path.exists(fn):
        return False
    try:
        r = json.load(open(fn))
    except Exception:
        return False
    if fx != 1 and r.get("split") != fx:
        return False
    if r.get("status") == "NO_CONTRACT":
        return not transient(r.get("ref_status"))
    return not transient(r.get("status"))


class Deadline(Exception):
    pass


def get_url(url):
    for attempt in range(5):
        if DEADLINE and time.time() + GAP + 5 > DEADLINE:
            raise Deadline()
        wait = GAP - (time.time() - _last[0])
        if wait > 0:
            time.sleep(wait)
        _last[0] = time.time(); stats["calls"] += 1
        try:
            with urllib.request.urlopen(url, timeout=40) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(30 * (attempt + 1)); continue
            stats["http_errors"] += 1
            return {"status": "HTTP_" + str(e.code), "message": e.read().decode(errors="replace")[:200].replace(KEY, "***")}
        except Exception:
            time.sleep(10)
    return {"status": "FAILED"}


def get(path, params):
    q = dict(params); q["apiKey"] = KEY
    return get_url("https://api.massive.com" + path + "?" + urllib.parse.urlencode(q))


def expiry_for(day):
    d = date.fromisoformat(day)
    f = d + timedelta(days=(4 - d.weekday()) % 7)
    while (f - d).days < 14:
        f += timedelta(days=7)
    return f


def bs_delta(S, K, T, v, call):
    if T <= 0 or v <= 0:
        return (1.0 if S > K else 0.0) if call else (-1.0 if S < K else 0.0)
    d1 = (math.log(S / K) + (R + v * v / 2) * T) / (v * math.sqrt(T))
    return N.cdf(d1) if call else N.cdf(d1) - 1


def ref_for(sym, fri, group):
    fx = factor(sym, min(t["entry"][:10] for t in group))
    fn = f"{OUT}/ref/{sym}_{fri.isoformat()}" + (f"_x{fx}" if fx != 1 else "") + ".json"
    if os.path.exists(fn):
        old = json.load(open(fn))
        if not transient(old.get("status")):
            return old                                         # rev 2: a failed lookup is asked again
    lo = min(t["S0"] for t in group) * 0.70 * fx; hi = max(t["S0"] for t in group) * 1.30 * fx
    params = {"underlying_ticker": sym, "as_of": min(t["entry"][:10] for t in group),
              "expiration_date.gte": (fri - timedelta(days=1)).isoformat(), "expiration_date.lte": fri.isoformat(),
              "strike_price.gte": round(lo, 2), "strike_price.lte": round(hi, 2), "limit": 1000}
    d = get("/v3/reference/options/contracts", params)
    rows = [[c["ticker"], c["contract_type"][0].upper(), c["strike_price"], c["expiration_date"]] for c in (d.get("results") or [])]
    nxt = d.get("next_url"); pages = 1
    while nxt and pages < 5:
        d = get_url(nxt + ("&" if "?" in nxt else "?") + "apiKey=" + KEY); pages += 1
        rows += [[c["ticker"], c["contract_type"][0].upper(), c["strike_price"], c["expiration_date"]] for c in (d.get("results") or [])]
        nxt = d.get("next_url")
    res = {"rows": rows, "status": d.get("status"), "message": str(d.get("message", ""))[:160]}
    json.dump(res, open(fn, "w"))
    return res


def main():
    T = json.load(open(os.path.join(HERE, "trades.json")))
    groups = {}
    for i, t in enumerate(T):
        t["i"] = i; t["fri"] = expiry_for(t["entry"][:10])
        groups.setdefault((t["s"], t["fri"]), []).append(t)
    done = 0; skipped = 0
    try:
        for (sym, fri), grp in sorted(groups.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            todo = [t for t in grp if not saved_ok(f"{OUT}/bars/{t['i']}.json", factor(sym, t["entry"][:10]))]
            if not todo:
                done += len(grp); continue
            ref = ref_for(sym, fri, grp)
            for t in todo:
                call = t["side"] == "C"
                cs = [r for r in ref["rows"] if r[1] == t["side"]]
                fx = factor(sym, t["entry"][:10]); S = t["S0"] * fx
                rec = {"i": t["i"], "s": sym, "side": t["side"], "entry": t["entry"], "S0": t["S0"], "split": fx}
                if cs:
                    exp = max(r[3] for r in cs)                    # the Friday (or the Thursday before a holiday)
                    cs = [r for r in cs if r[3] == exp]
                    t0 = datetime.fromisoformat(t["entry"].replace(" ", "T"))
                    Ty = max(1e-6, (datetime.fromisoformat(exp + "T16:00") - t0).total_seconds() / 86400 / 365)
                    best = min(cs, key=lambda r: abs(abs(bs_delta(S, r[2], Ty, t["iv"], call)) - TARGET))
                    rec.update({"contract": best[0], "strike": best[2], "expiry": exp, "delta_est": round(bs_delta(S, best[2], Ty, t["iv"], call), 3)})
                    end = (t0.date() + timedelta(days=7)).isoformat()
                    h = get(f"/v2/aggs/ticker/{best[0]}/range/1/hour/{t0.date().isoformat()}/{end}", {"adjusted": "true", "sort": "asc", "limit": 5000})
                    rec["status"] = h.get("status")
                    rec["bars"] = [[b["t"], b.get("o"), b.get("h"), b.get("l"), b.get("c"), b.get("v"), b.get("n")] for b in (h.get("results") or [])]
                else:
                    rec.update({"status": "NO_CONTRACT", "ref_status": ref.get("status"), "bars": []}); skipped += 1
                json.dump(rec, open(f"{OUT}/bars/{t['i']}.json", "w"), separators=(",", ":"))
                done += 1
    except Deadline:
        pass
    have = sum(1 for t in T if saved_ok(f"{OUT}/bars/{t['i']}.json", factor(t["s"], t["entry"][:10])))
    retry = sum(1 for t in T if os.path.exists(f"{OUT}/bars/{t['i']}.json") and not saved_ok(f"{OUT}/bars/{t['i']}.json", factor(t["s"], t["entry"][:10])))
    prog = {"utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "trades": len(T), "have": have,
            "to_retry": retry, "calls_this_run": stats["calls"], "http_errors_this_run": stats["http_errors"], "finished": have >= len(T)}
    json.dump(prog, open(OUT + "/progress.json", "w"), indent=1)
    print(f"r38 pull (rev 3): {have} of {len(T)} trades saved, {retry} to retry - {stats['calls']} calls this run - {stats['http_errors']} HTTP errors - "
          + ("FINISHED - download the artifact" if prog["finished"] else "run the workflow again to continue"))


if __name__ == "__main__":
    main()
