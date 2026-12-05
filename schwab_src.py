# Structure One feed · Schwab price source (v386, 2 Dec 2026).
#   Used by feed.py and forming.py when the repo variable FEED_SRC is "shadow" or "schwab"
#   and the secrets SCHWAB_APP_KEY / SCHWAB_APP_SECRET / SCHWAB_REFRESH_TOKEN are set.
#   Same weekly sign-in as the heps repo's Option chains job (SCHWAB_SIGNIN.py saves the token to both repos).
#   Read-only market data: it calls only /v1/oauth/token, /marketdata/v1/pricehistory and (Feed 429, context.py) /marketdata/v1/quotes.
#   The short-lived access token (30 min) is cached in the runner's temp folder, never in the repo, never printed.
#   Every failure returns None / an empty frame: the caller falls back to Yahoo.
import base64
import hashlib
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import pandas as pd

API = "https://api.schwabapi.com"
ET = "America/New_York"
CACHE = os.path.join(os.environ.get("RUNNER_TEMP") or "/tmp", "s1_schwab_token.json")
COLS = ["Open", "High", "Low", "Close", "Volume"]
# NYSE 1:00 PM closes. Schwab serves the after-hours bars of these days as if they were regular hours, so they are cut at 13:00.
EARLY = {"2026-11-27", "2026-12-24", "2027-11-26", "2027-12-24"}


def mode():
    m = os.environ.get("FEED_SRC", "").strip().lower()
    return m if m in ("shadow", "schwab") else "yahoo"


class Schwab:
    def __init__(self):
        self.key = os.environ.get("SCHWAB_APP_KEY", "").strip()
        self.secret = os.environ.get("SCHWAB_APP_SECRET", "").strip()
        self.refresh = os.environ.get("SCHWAB_REFRESH_TOKEN", "").strip()
        self.token = None
        self.state = "not set up"
        self.calls = 0

    def _tag(self):
        return hashlib.sha256(self.refresh.encode()).hexdigest()[:12]

    def login(self, force=False):
        if not (self.key and self.secret and self.refresh):
            return False
        if not force:
            try:
                c = json.load(open(CACHE))
                if c.get("tag") == self._tag() and c.get("exp", 0) > time.time() + 120:
                    self.token, self.state = c["at"], "ok"
                    return True
            except Exception:
                pass
        body = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": self.refresh}).encode()
        auth = base64.b64encode((self.key + ":" + self.secret).encode()).decode()
        req = urllib.request.Request(API + "/v1/oauth/token", data=body, method="POST", headers={
            "Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                js = json.load(r)
        except urllib.error.HTTPError as e:
            self.state = "sign-in expired" if e.code in (400, 401) else "sign-in error %d" % e.code
            return False
        except Exception:
            self.state = "sign-in error"
            return False
        self.token = js.get("access_token")
        if not self.token:
            self.state = "sign-in error"
            return False
        self.state = "ok"
        try:
            fd = os.open(CACHE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump({"tag": self._tag(), "at": self.token,
                           "exp": time.time() + int(js.get("expires_in") or 1800)}, f)
        except Exception:
            pass
        return True

    def get(self, path, **q):
        url = API + path + "?" + urllib.parse.urlencode(q)
        relog = False
        for attempt in range(4):
            req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.token,
                                                       "Accept": "application/json"})
            try:
                self.calls += 1
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    time.sleep(3 + attempt * 3)
                    continue
                if e.code == 401 and not relog and self.login(force=True):
                    relog = True
                    continue
                raise
        raise RuntimeError("rate limited")

    def bars(self, sym, minutes, start, end=None):
        """Regular-hours candles of `minutes` (1, 5, 10, 15 or 30), start-stamped in New York time, Yahoo's column names.
        Includes the candle still in progress (the caller decides what is completed)."""
        end = end or pd.Timestamp.now(tz=ET)
        js = self.get("/marketdata/v1/pricehistory", symbol=sym, periodType="day", frequencyType="minute",
                      frequency=int(minutes), startDate=int(start.timestamp() * 1000),
                      endDate=int(end.timestamp() * 1000), needExtendedHoursData="false",
                      needPreviousClose="false")
        c = js.get("candles") or []
        if not c:
            return pd.DataFrame(columns=COLS)
        df = pd.DataFrame(c)
        df.index = pd.DatetimeIndex(pd.to_datetime(df["datetime"], unit="ms", utc=True)).tz_convert(ET)
        df = df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume"})
        df = df[COLS].astype(float)
        t = df.index.time
        df = df[(t >= pd.Timestamp("09:30").time()) & (t < pd.Timestamp("16:00").time())]
        early = df.index.strftime("%Y-%m-%d").isin(list(EARLY)) & (df.index.time >= pd.Timestamp("13:00").time())
        df = df[~early]
        return df[~df.index.duplicated(keep="last")].sort_index()


def client():
    """(signed-in client or None, state text). None when the mode is yahoo, the secrets are missing or the sign-in failed."""
    if mode() == "yahoo":
        return None, "off"
    s = Schwab()
    return (s if s.login() else None), s.state
