"""Skips most of the first day's wait: fills the last day of market minutes from PumpAPI's public archive.

The engine needs a day of one-minute candles before a coin's features mean anything. The archive holds every event the
live feed sends, hour by hour (ingest/replay_pull.py), so its last hours are fed through the live feed's own aggregator
(ingest/pumpstream.Aggregator) and land in the same table. Hours are read oldest first, as they happened; only minutes
before the live feed's first are written, so none is counted twice. Runs once; if the archive is out of reach the engine
starts anyway and simply warms up from the live feed."""
from __future__ import annotations

import io
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx
import orjson
import zstandard

from .. import config
from ..db.apilog import record_event
from ..db.connection import transaction
from ..ingest import pumpstream
from ..ingest.replay_pull import _download
from . import treasury

log = logging.getLogger(__name__)
HOURS, WAIT_LAST_S, POLL_S = 30, 3.5 * 3600.0, 120.0
KEY = "arena_backfill"


def _status(**kv) -> None:
    with transaction() as conn:
        treasury.put(conn, KEY, {**treasury.get(conn, KEY), **kv, "updated_at": datetime.now(timezone.utc).isoformat()})


def feed(agg: "pumpstream.Aggregator", path, before: float) -> int:
    """One archive hour through the aggregator; its trades from ``before`` on (the live feed's) are left out."""
    n = 0; last = None
    with open(path, "rb") as fh, zstandard.ZstdDecompressor().stream_reader(fh) as rd:
        for line in io.BufferedReader(rd, buffer_size=8 << 20):
            try:
                e = orjson.loads(line)
            except orjson.JSONDecodeError:
                continue
            ts = e.get("timestamp")
            if ts is None or ts / 1000.0 >= before:
                continue
            agg.ingest(e); n += 1
            m = int(ts // 60000) * 60
            if last is not None and m > last + 120:
                agg.flush(m - 120)
            last = m if last is None else max(last, m)
    if last is not None:
        agg.flush(min(last + 60, int(before)))
    agg.write_creates(); agg.write_pools(); agg.write_quotes()
    return n


def first_live_minute(stop: threading.Event) -> float | None:
    while not stop.wait(2.0):
        with transaction() as conn:
            r = conn.execute("SELECT min(ts) AS t FROM pump_minutes WHERE ts > now() - interval '15 minutes'").fetchone()
        if r and r["t"]:
            return r["t"].timestamp()
    return None


def run(stop: threading.Event) -> str:
    with transaction() as conn:
        done = treasury.get(conn, KEY).get("state") in ("done", "skipped")
        have = conn.execute("SELECT count(DISTINCT date_trunc('hour', ts)) AS n FROM pump_minutes WHERE ts > now() - interval '26 hours'").fetchone()["n"]
    if done or have >= 24:
        return "not needed"
    t0 = first_live_minute(stop)
    if t0 is None:
        return "stopped"
    end = datetime.fromtimestamp(t0, timezone.utc).replace(minute=0, second=0, microsecond=0)
    hours = [end - timedelta(hours=h) for h in range(HOURS, -1, -1)]
    _status(state="running", hours_done=0, hours_total=len(hours)); began = time.time(); ok = 0
    tmp = config.DATA_DIR / "arena" / "archive"; tmp.mkdir(parents=True, exist_ok=True)
    agg = pumpstream.Aggregator()
    try:
        pumpstream.load_skill(agg)
    except Exception:
        log.exception("wallet skill table not loaded for the backfill")
    with httpx.Client(headers={"User-Agent": "flypaper arena"}, timeout=httpx.Timeout(60.0, read=600.0), follow_redirects=True) as client:
        for h in hours:
            f = tmp / f"{h:%Y%m%d%H}.zst"
            while True:
                if stop.is_set():
                    return "stopped"
                try:
                    got = _download(client, h, f, stop)
                except InterruptedError:
                    return "stopped"
                except Exception as e:
                    log.warning("archive hour %s: %s", h, type(e).__name__); got = 0
                if got > 0:
                    break
                if time.time() - began > WAIT_LAST_S + HOURS * 300 or (got == 0 and time.time() - began > 1800 and ok == 0):
                    _status(state="skipped", why="the archive could not be read; warming up from the live feed")
                    record_event("warning", "arena", "history not filled from the archive: warming up from the live feed")
                    return "skipped"
                stop.wait(POLL_S if got < 0 else 15.0)                 # the newest hours appear an hour or two late
            try:
                n = feed(agg, f, t0); ok += 1
                log.info("archive hour %s: %d events", h, n)
            finally:
                f.unlink(missing_ok=True)
            _status(hours_done=ok)
    _status(state="done"); record_event("info", "arena", f"{ok} hours of market history filled from the archive in {(time.time() - began) / 60:.0f} min")
    return "done"
