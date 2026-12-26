"""The first day's market history from the public archive: the same minutes the live feed would have written, none twice."""
import json
import threading
import time
from datetime import datetime, timezone

import httpx
import zstandard

from fly_trader import config
from fly_trader.arena import backfill, treasury
from fly_trader.db.connection import transaction

M, WSOL = "BfTestCoinpump", "So11111111111111111111111111111111111111112"


def ev(t, a, **kw):
    return {"timestamp": int(t * 1000), "action": a, "mint": M, "signature": f"bf{t}{a}", "txSigner": "W1", "block": int(t * 2), **kw}


def hour(h, events):
    return zstandard.ZstdCompressor().compress("\n".join(json.dumps(e) for e in events if h <= e["timestamp"] / 1000 < h + 3600).encode())


def test_archive_hours_become_minutes_before_the_live_feeds_first(db_conn, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path); monkeypatch.setattr(backfill, "HOURS", 2); monkeypatch.setattr(backfill, "POLL_S", 0.01)
    monkeypatch.setattr(backfill.pumpstream, "load_skill", lambda agg: None)
    t0 = (time.time() // 3600) * 3600 + 600; start = t0 - 600 - 7200           # the live feed's first minute: ten past
    with transaction() as c:
        c.execute("DELETE FROM pump_minutes WHERE mint = %s", (M,)); c.execute("DELETE FROM corpus_meta WHERE mint = %s", (M,)); c.execute("DELETE FROM pump_events WHERE mint = %s", (M,))
        c.execute("DELETE FROM ui_settings WHERE key = 'arena_backfill'"); c.execute("DELETE FROM pump_minutes WHERE ts > now() - interval '40 hours'")
        c.execute("INSERT INTO pump_minutes (mint, ts, close, buy_sol) VALUES (%s, %s, 9, 9)", (M, datetime.fromtimestamp(t0, timezone.utc)))
    es = [ev(start + 5, "create", pool="pump", name="Bf", symbol="BF", supply=1e9, initialBuy=1e7, quoteAmount=0.5),
          ev(start + 60, "migrate", pool="pump-amm", poolId="PBF", quoteInPool=85.0, quoteMint=WSOL)]
    for k in range(3, 135):                                                      # runs past the live feed's first minute
        es.append(ev(start + 60 * k + 7, "buy", pool="pump-amm", poolId="PBF", quoteMint=WSOL, price=1e-6 * (1 + k / 1000), quoteAmount=1.5, tokenAmount=1e6, quoteInPool=90.0, poolFeeRate=0.003))
    asked = []

    def serve(req):
        h = datetime.strptime(str(req.url.path), "/%Y/%m/%d/%H.jsonl.zst").replace(tzinfo=timezone.utc).timestamp(); asked.append(h)
        return httpx.Response(404) if asked.count(h) == 1 and h == t0 - 600 else httpx.Response(200, content=hour(h, es))      # the newest hour is late once
    real = httpx.Client
    monkeypatch.setattr(backfill.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(serve), **kw))
    monkeypatch.setattr(backfill, "first_live_minute", lambda stop: t0)
    assert backfill.run(threading.Event()) == "done"
    with transaction() as c:
        rows = c.execute("SELECT ts, close, buy_sol, n_buys, resq_sol FROM pump_minutes WHERE mint = %s ORDER BY ts", (M,)).fetchall()
        assert len(rows) == (130 - 3) + 1 and rows[-1]["close"] == 9 and rows[-1]["buy_sol"] == 9          # the live minute is untouched
        assert all(r["n_buys"] == 1 and r["buy_sol"] == 1.5 and r["resq_sol"] == 90.0 for r in rows[:-1])   # each once, whole
        m = c.execute("SELECT symbol, creator, rq0 FROM corpus_meta WHERE mint = %s", (M,)).fetchone()
        assert m == {"symbol": "BF", "creator": "W1", "rq0": 85.0} and treasury.get(c, "arena_backfill")["state"] == "done"
        c.execute("DELETE FROM pump_minutes WHERE mint = %s", (M,)); c.execute("DELETE FROM corpus_meta WHERE mint = %s", (M,))
    assert backfill.run(threading.Event()) == "not needed" and not list((tmp_path / "arena" / "archive").iterdir())
