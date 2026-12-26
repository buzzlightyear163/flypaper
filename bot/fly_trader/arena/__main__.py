"""FLYPAPER's bot: ``python -m fly_trader.arena``. The market feed, the arena on fly-trader's minute engine, the treasury's
money and the website's updates, in one process. No console and no open port."""
from __future__ import annotations

import logging
import os
import signal
import threading
import time

from .. import config
from ..agent import minute_engine, runner
from ..db.apilog import record_event
from ..db.connection import transaction
from ..ingest import pumpstream
from ..logging_setup import setup
from . import backfill, treasury
from .book import admit
from .publisher import Publisher

log = logging.getLogger("fly_trader.arena")


def forever(name: str, fn, stop: threading.Event) -> threading.Thread:
    def loop() -> None:
        wait = 5.0
        while not stop.is_set():
            t = time.time()
            try:
                fn(stop)
            except Exception:
                log.exception("%s stopped; started again in %.0f s", name, wait)
            wait = 5.0 if time.time() - t > 600 else min(wait * 2, 300.0)
            stop.wait(wait)
    th = threading.Thread(target=loop, name=name, daemon=True); th.start()
    return th


def engine(stop: threading.Event) -> None:
    lock = runner.acquire_runner_lock()
    try:
        minute_engine.main(stop_event=stop, live=bool(config.LIVE_ENABLED), admit=admit)
    finally:
        from ..agent import live_first
        live_first.stop_mirrors(); lock.close()


def prune(stop: threading.Event) -> None:
    while not stop.wait(3600.0):
        with transaction() as conn:
            conn.execute("DELETE FROM decisions WHERE kind = 'blocked' AND ts < now() - interval '2 days'")
            conn.execute("DELETE FROM api_calls WHERE ts < now() - interval '3 days'")
            conn.execute("DELETE FROM beats WHERE ts < now() - interval '14 days'")


def main() -> None:
    setup("arena")
    if config.LIVE_WITHOUT_HANDOVER:
        raise SystemExit("LIVE_WITHOUT_HANDOVER must be 0: the wallet trades only a fly that earned it on paper")
    stop = threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    with transaction() as conn:
        treasury.ensure_tables(conn)
    record_event("info", "arena", "FLYPAPER starting")
    ths = [forever("feed", lambda s: pumpstream.main(stop_event=s), stop)]
    url, token = os.environ.get("ARENA_URL", ""), os.environ.get("ARENA_TOKEN", "")
    if url and token:
        Publisher(stop, url, token).start()
    treasury.Money(stop).start(); forever("prune", prune, stop)
    log.info("market history: %s", backfill.run(stop))
    ths.append(forever("engine", engine, stop))
    stop.wait()
    for t in ths:
        t.join(20.0)


if __name__ == "__main__":
    main()
