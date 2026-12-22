"""Small GraphQL client for GRID Open Access, with the Open Access rate limits built in.

Open Access limits (GRID help center, "What are the rate limits for our products?"):
  Central Data:  20 requests per minute
  Series State: 180 requests per minute overall, 6 per minute for any one series
The key is read from the GRID_API_KEY environment variable and sent as the x-api-key header.
"""
from __future__ import annotations

import collections
import json
import os
import time
import urllib.error
import urllib.request

CENTRAL_URL = "https://api-op.grid.gg/central-data/graphql"
SERIES_STATE_URL = "https://api-op.grid.gg/live-data-feed/series-state/graphql"
VALORANT_TITLE_ID = "6"

CENTRAL_PER_MIN = 20
STATE_PER_MIN = 180
STATE_PER_SERIES_PER_MIN = 6


class GridError(RuntimeError):
    pass


class _Window:
    """Sliding one-minute window that sleeps until a request slot is free."""

    def __init__(self, limit: int, period: float = 60.0):
        self.limit, self.period = limit, period
        self.times: collections.deque[float] = collections.deque()

    def wait(self) -> None:
        now = time.monotonic()
        while self.times and now - self.times[0] >= self.period:
            self.times.popleft()
        if len(self.times) >= self.limit:
            time.sleep(self.period - (now - self.times[0]) + 0.05)
            return self.wait()
        self.times.append(time.monotonic())


class GridClient:
    def __init__(self, api_key: str | None = None, transport=None):
        self.api_key = api_key or os.environ.get("GRID_API_KEY", "")
        if not self.api_key and transport is None:
            raise GridError("GRID_API_KEY is not set. Add it as an environment variable or repo secret.")
        self._transport = transport or self._http
        self._central = _Window(CENTRAL_PER_MIN)
        self._state = _Window(STATE_PER_MIN)
        self._per_series: dict[str, _Window] = {}

    def _http(self, url: str, query: str, variables: dict) -> dict:
        body = json.dumps({"query": query, "variables": variables}).encode()
        req = urllib.request.Request(
            url, data=body, headers={"Content-Type": "application/json", "x-api-key": self.api_key}
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            if e.code == 429:
                return {"errors": [{"message": "rate limited (HTTP 429)"}]}
            raise GridError(f"HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from e

    def _call(self, url: str, query: str, variables: dict, windows: list[_Window],
              attempts: int = 5) -> dict:
        for attempt in range(attempts):
            for w in windows:
                w.wait()
            try:
                res = self._transport(url, query, variables)
            except (urllib.error.URLError, TimeoutError) as e:
                res = {"errors": [{"message": f"network error: {e}"}]}
            errors = res.get("errors")
            if not errors:
                return res.get("data") or {}
            text = json.dumps(errors)
            if attempt + 1 < attempts and ("rate" in text.lower() or "network error" in text):
                time.sleep(10 * (attempt + 1))
                continue
            raise GridError(text[:500])
        raise GridError("no attempts made")

    def central(self, query: str, variables: dict | None = None) -> dict:
        return self._call(CENTRAL_URL, query, variables or {}, [self._central])

    def series_state(self, query: str, series_id: str, attempts: int = 5) -> dict:
        """attempts=1 suits the live poller: its next poll is the retry, and waiting would stall every series."""
        per = self._per_series.setdefault(series_id, _Window(STATE_PER_SERIES_PER_MIN))
        return self._call(SERIES_STATE_URL, query, {"id": series_id}, [self._state, per], attempts)
