"""Sends the arena's state to the website once a minute: every fly's result, every paper and live trade, the treasury, the
buybacks and the brain's activity. One way out over HTTPS with a token of its own; the answer carries the operator's few
settings (the coin's address, pause, resume, clear the drawdown stop). No key, balance history or order detail leaves."""
from __future__ import annotations

import base64
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone

import httpx

from .. import config
from ..agent import live_first, rails
from ..db.apilog import record_event
from ..db.connection import transaction
from . import genes as G
from . import treasury
from .book import BRAIN, MODEL

log = logging.getLogger(__name__)
TRADES = """SELECT p.id, p.book, p.mint, COALESCE(m.symbol, t.symbol) AS symbol, p.opened_at, p.closed_at, p.cost_sol, p.realized_sol, p.entry_price, p.last_mark_price, p.exit_price,
                   p.forced_exit_kind, p.strategy, p.status, d.detail->>'book' AS of_book, d.reason,
                   (SELECT signature FROM orders o WHERE p.book = 'live' AND o.book = 'live' AND o.decision_id = p.entry_decision_id AND o.status = 'confirmed' ORDER BY o.id DESC LIMIT 1) AS buy_tx,
                   (SELECT signature FROM orders o WHERE p.book = 'live' AND o.book = 'live' AND o.decision_id = p.exit_decision_id AND o.status = 'confirmed' ORDER BY o.id DESC LIMIT 1) AS sell_tx
            FROM positions p LEFT JOIN corpus_meta m ON m.mint = p.mint LEFT JOIN tokens t ON t.mint = p.mint LEFT JOIN decisions d ON d.id = p.entry_decision_id
            WHERE (p.book = 'live' OR p.book LIKE 'paper_fly_%%') AND (p.status = 'open' OR p.closed_at > %s) ORDER BY p.id"""


def iso(t):
    return t.isoformat() if t is not None else None


def fly_of(book: str | None) -> int | None:
    return int(book[-2:]) if book and book.startswith("paper_fly_") else None


def trade(r: dict) -> dict:
    live = r["book"] == "live"; cost = float(r["cost_sol"] or 0); closed = r["status"] == "closed"
    if closed:
        pct = float(r["realized_sol"] or 0) / cost if cost else None
    else:
        pct = float(r["last_mark_price"]) / float(r["entry_price"]) - 1 if r["last_mark_price"] and r["entry_price"] else None
    return {"id": int(r["id"]), "fly": fly_of(r["of_book"] if live else r["book"]), "live": live, "mint": r["mint"], "symbol": (r["symbol"] or "")[:24] or None, "opened_at": iso(r["opened_at"]),
            "closed_at": iso(r["closed_at"]) if closed else None, "sol": round(cost, 6), "pnl_sol": round(float(r["realized_sol"] or 0), 6) if closed else None,
            "pct": round(pct, 5) if pct is not None else None, "exit": (r["forced_exit_kind"] or "time") if closed else None, "why": (r["reason"] or "")[:160] or None,
            "buy_tx": r["buy_tx"], "sell_tx": r["sell_tx"]}


class Publisher(threading.Thread):
    def __init__(self, stop: threading.Event, url: str, token: str):
        super().__init__(name="arena-publisher", daemon=True)
        self.stop_event, self.url, self.token = stop, url, token; self.since = datetime.now(timezone.utc) - timedelta(days=14); self.brain_at = 0.0; self.acks: list = []

    def run(self) -> None:
        with httpx.Client(timeout=30.0) as c:
            while not self.stop_event.wait((25.0 - time.time() % 60.0) % 60.0 or 60.0):       # second 25 of every minute: the engine is done with it
                try:
                    body, mark = self.snapshot()
                    r = c.post(self.url, json=body, headers={"x-arena-token": self.token})
                    if r.status_code == 200:
                        self.since = mark; self.acks = []; self.apply(r.json())
                    else:
                        log.warning("website update refused: %s", r.status_code)
                except Exception as e:
                    log.warning("website update failed: %s", type(e).__name__)
                self.stop_event.wait(1.0)

    def snapshot(self) -> tuple[dict, datetime]:
        now = datetime.now(timezone.utc)
        with transaction() as conn:
            treasury.ensure_tables(conn)
            st = treasury.get(conn, "arena_status"); info = st.get("flies") or {}
            flies = []
            for i, g in G.FLIES.items():
                b = G.book_of(i); r = treasury.result(conn, b, now); x = info.get(str(i)) or {}
                n_open = conn.execute("SELECT count(*) AS n FROM positions WHERE book = %s AND status = 'open'", (b,)).fetchone()["n"]
                flies.append({"id": i, "genes": g.public(), **{k: round(v, 6) if isinstance(v, float) else v for k, v in r.items()}, "open": int(n_open), "halted": rails.book_halted(conn, b),
                              "line": x.get("line"), "lessons": x.get("lessons") or 0, "learned": x.get("learned") or 0.0})
            trades = [trade(dict(r)) for r in conn.execute(TRADES, (self.since - timedelta(minutes=5),)).fetchall()]
            picks = [{"at": iso(r["at"]), "fly": r["fly"], "ret24": r["ret24"], "note": r["note"]} for r in conn.execute("SELECT * FROM arena_picks ORDER BY at DESC LIMIT 30").fetchall()]
            money = [{"id": int(r["id"]), "kind": r["kind"], "at": iso(r["ts"]), "day": str(r["day"]) if r["day"] else None, "sol": r["sol"], "tokens": str(r["tokens"]) if r["tokens"] is not None else None, "tx": r["tx"]}
                     for r in conn.execute("SELECT * FROM arena_money WHERE status = 'done' ORDER BY id DESC LIMIT 200").fetchall()]
            w = conn.execute("SELECT ts, sol_free, wealth, drawdown FROM wealth_marks WHERE book = 'live' ORDER BY ts DESC LIMIT 1").fetchone()
            c = rails.load_circuit(conn); bf = treasury.get(conn, "arena_backfill"); fc = treasury.get(conn, "arena_fee_config")
            first = conn.execute("SELECT min(ts) AS t FROM pump_minutes WHERE ts > now() - interval '3 days'").fetchone()["t"]
        treas = {"wallet": self.wallet(), "holder": st.get("holder"), "live": bool(st.get("live")), "ready": live_first.signing_refused("sol") is None, "sol": float(w["sol_free"]) if w else None,
                 "value": float(w["wealth"]) if w else None, "drawdown": float(w["drawdown"] or 0) if w else None, "stopped": bool(c.kill_switch), "paused": bool(c.entries_paused),
                 "buyback_share": treasury.BUYBACK_SHARE, "fees_connected": bool(fc.get("names_us")), "min_closed": treasury.MIN_CLOSED}
        body = {"at": iso(now), "engine": {k: st.get(k) for k in ("minute", "coins_traded", "eligible", "fresh", "trading")} | {"history_from": iso(first), "backfill": bf, "model": MODEL},
                "flies": flies, "trades": trades, "picks": picks, "money": money, "treasury": treas, "acks": self.acks}
        if BRAIN.exists() and BRAIN.stat().st_mtime > self.brain_at:
            self.brain_at = BRAIN.stat().st_mtime; body["brain"] = base64.b64encode(BRAIN.read_bytes()).decode()
        return body, now

    @staticmethod
    def wallet() -> str | None:
        from ..chain.keys import WalletKeyError, bot_pubkey
        try:
            return bot_pubkey()
        except WalletKeyError:
            return None

    def apply(self, ans: dict) -> None:
        """The operator's settings (they live in the website's database, which only the operator can write)."""
        import base58
        ca = (ans.get("ca") or "").strip()
        try:
            good = len(base58.b58decode(ca)) == 32 if ca else False
        except ValueError:
            good = False
        with transaction() as conn:
            if good and treasury.get(conn, "arena_coin").get("ca") != ca:
                treasury.put(conn, "arena_coin", {"ca": ca}); record_event("info", "arena", "coin address set", {"ca": ca})
            for cmd in ans.get("commands") or []:
                k = cmd.get("cmd")
                if k in ("pause", "resume"):
                    conn.execute("UPDATE circuit_state SET entries_paused = %s, updated_at = now() WHERE id = 1", (k == "pause",))
                elif k == "clear_stop":
                    conn.execute("UPDATE circuit_state SET kill_switch = false, kill_reason = NULL, peak_wealth = NULL, tripped = false, fail_count = 0, updated_at = now() WHERE id = 1")
                    conn.execute("INSERT INTO circuit_events (kind, detail) VALUES ('reset', '{\"kill\": true}')")
                self.acks.append(cmd.get("id")); record_event("info", "arena", f"operator: {k}")
