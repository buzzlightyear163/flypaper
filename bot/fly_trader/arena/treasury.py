"""Who trades the treasury wallet, and what the wallet does besides trading: creator fees in, buybacks out.

- ``review``: at the first minute of each UTC day the fly with the best paper result of the last 24 hours (its book's
  wealth, open positions counted at what they would sell for, after fees) takes the wallet. It needs ``MIN_CLOSED`` closed
  paper trades ever, one in the last day, no drawdown halt, and a result above zero; when no fly has that the treasury
  rests: it opens nothing, and what it holds is still sold on schedule. The very first pick does not wait for midnight.
- ``Money``: a thread of its own. Claims the coin's creator fees to the wallet, and once a day spends ``BUYBACK_SHARE`` of the
  profit the wallet realized the day before on $FLYPAPER. Both only for a coin whose fee sharing on pump.fun names this
  wallet, so a wrong address can never be bought."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

from .. import config
from ..agent import handover, live_first, rails
from ..db.apilog import record_event
from ..db.connection import transaction
from . import genes as G

log = logging.getLogger(__name__)
MIN_CLOSED = int(os.environ.get("HANDOVER_MIN_TRADES") or 20)
BUYBACK_SHARE = float(os.environ.get("BUYBACK_SHARE") or 0.5)
BUYBACK_MIN_SOL, FEES_MIN_SOL, FEES_EVERY_S, RETRY_S = 0.01, 0.005, 900.0, 3600.0
HALT_REST = timedelta(hours=24)
DDL = ["""CREATE TABLE IF NOT EXISTS arena_picks (at timestamptz PRIMARY KEY, day date NOT NULL, fly int, ret24 double precision, closed int, note text)""",
       """CREATE TABLE IF NOT EXISTS arena_money (id bigserial PRIMARY KEY, kind text NOT NULL, day date, ts timestamptz NOT NULL DEFAULT now(), status text NOT NULL,
          sol double precision, tokens numeric(40,0), tx text, note text)""",
       "CREATE UNIQUE INDEX IF NOT EXISTS arena_buyback_day ON arena_money (day) WHERE kind = 'buyback'"]


def ensure_tables(conn) -> None:
    for s in DDL:
        conn.execute(s)


def put(conn, key: str, value: dict) -> None:
    conn.execute("INSERT INTO ui_settings (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now()", (key, json.dumps(value, default=str)))


def get(conn, key: str) -> dict:
    r = conn.execute("SELECT value FROM ui_settings WHERE key = %s", (key,)).fetchone()
    return (r["value"] if isinstance(r["value"], dict) else json.loads(r["value"])) if r and r["value"] else {}


def holder(conn) -> int | None:
    v = handover.state(conn, "sol")
    return int(v["fly"]) if v and v.get("fly") is not None else None


def result(conn, book: str, now: datetime) -> dict:
    """A paper book's last 24 hours: wealth now against wealth then (its starting money when it is younger than a day)."""
    cap = config.CAPITAL_SOL; since = now - timedelta(hours=24)
    w = conn.execute("SELECT wealth, drawdown FROM wealth_marks WHERE book = %s ORDER BY ts DESC LIMIT 1", (book,)).fetchone()
    w0 = conn.execute("SELECT wealth FROM wealth_marks WHERE book = %s AND ts <= %s ORDER BY ts DESC LIMIT 1", (book, since)).fetchone()
    c = conn.execute("SELECT count(*) AS n, count(*) FILTER (WHERE closed_at > %s) AS n24, count(*) FILTER (WHERE realized_sol > 0) AS wins FROM positions WHERE book = %s AND status = 'closed'",
                     (since, book)).fetchone()
    now_w = float(w["wealth"]) if w else cap; base = float(w0["wealth"]) if w0 else cap
    return {"wealth": now_w, "ret24": now_w / base - 1 if base > 0 else 0.0, "ret": now_w / cap - 1, "closed": int(c["n"]), "closed24": int(c["n24"]), "wins": int(c["wins"]),
            "drawdown": float(w["drawdown"] or 0.0) if w else 0.0}


def review(conn, flies, m1: datetime, current: int | None) -> int | None:
    last = conn.execute("SELECT day FROM arena_picks ORDER BY at DESC LIMIT 1").fetchone(); day = m1.date()
    if last is not None and last["day"] >= day:
        return current
    res = {f.id: result(conn, f.book, m1) for f in flies}
    fit = [i for i, r in res.items() if r["closed"] >= MIN_CLOSED and r["closed24"] >= 1 and not rails.book_halted(conn, G.book_of(i))]
    if not fit and last is None:
        return None                                   # nobody has passed the paper gate yet: look again next minute
    best = max(fit, key=lambda i: res[i]["ret24"], default=None)
    win = best if best is not None and res[best]["ret24"] > 0 else None
    note = f"{G.label(win)} had the best paper day" if win else "no fly made money on paper in the last 24 hours: the treasury rests"
    conn.execute("INSERT INTO arena_picks (at, day, fly, ret24, closed, note) VALUES (%s,%s,%s,%s,%s,%s)",
                 (m1, day, win, res[win]["ret24"] if win else None, res[win]["closed24"] if win else None, note))
    handover.record(conn, {"fly": win, "at": m1.isoformat(), "from": current}, "sol")       # kept with fly null: held coins are still sold
    record_event("info", "arena", note, {"fly": win, "from": current, "results": {G.label(i): round(r["ret24"], 5) for i, r in res.items()}})
    return win


def unhalt_rested(conn, flies, now: datetime) -> None:
    """A fly halted by its own 20 % drawdown sits out a day, then may buy again from its present wealth."""
    for f in flies:
        r = conn.execute("SELECT halted, updated_at FROM book_state WHERE book = %s", (f.book,)).fetchone()
        if r and r["halted"] and now - r["updated_at"] > HALT_REST:
            conn.execute("UPDATE book_state SET halted = false, reason = NULL, peak = NULL, updated_at = now() WHERE book = %s", (f.book,))
            conn.execute("INSERT INTO circuit_events (kind, detail) VALUES ('book_resumed', %s)", (json.dumps({"book": f.book}),))


class Money(threading.Thread):
    """Creator fees in, buybacks out."""

    def __init__(self, stop: threading.Event):
        super().__init__(name="arena-money", daemon=True)
        self.stop_event = stop; self.fees_at = 0.0; self.tried: dict = {}

    def run(self) -> None:
        while not self.stop_event.wait(30.0):
            try:
                self.step()
            except Exception:
                log.exception("treasury money step failed")

    def step(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        if live_first.signing_refused("sol"):
            return
        with transaction() as conn:
            mint = get(conn, "arena_coin").get("ca")
        if not mint or not live_first.mid_minute(now):
            return
        if now - self.fees_at >= FEES_EVERY_S:
            self.fees_at = now; self.claim(mint)
        day = datetime.fromtimestamp(now, timezone.utc).date() - timedelta(days=1)
        if now - self.tried.get(day, 0.0) >= RETRY_S:
            self.tried = {day: now}; self.buyback(mint, day)

    # ---- fees
    def built(self, mint: str) -> dict:
        """pump.fun's own SDK builds the payout (tools/fees/build.cjs); it gets the wallet's address, never its key."""
        from ..chain.keys import bot_pubkey
        env = {"PATH": os.environ.get("PATH", ""), "RPC_URL": config.helius_http_url(), "HOME": "/tmp"}
        p = subprocess.run(["node", str(config.REPO_ROOT / "tools" / "fees" / "build.cjs"), mint, bot_pubkey()], env=env, capture_output=True, text=True, timeout=60,
                           **({"user": 65534, "group": 65534, "extra_groups": []} if os.geteuid() == 0 else {}))    # as nobody: it cannot read this process's keys
        if p.returncode:
            raise RuntimeError("the fee payout could not be built")          # stderr may hold the RPC address: never logged
        return json.loads(p.stdout.strip().splitlines()[-1])

    def claim(self, mint: str) -> None:
        from ..signer import client
        from ..signer.policy import PolicyError
        b = self.built(mint)
        with transaction() as conn:
            put(conn, "arena_fee_config", {"mint": mint, "names_us": bool(b.get("share_bps")), "share_bps": b.get("share_bps") or 0, "why": b.get("why")})
        if not b.get("tx"):
            return
        rpc = self.rpc()
        with self.quiet():
            try:
                s = client.get().call("sign_payout", tx=b["tx"], min_gain=int(FEES_MIN_SOL * 1e9))
            except PolicyError as e:
                if e.code == "policy":
                    record_event("error", "arena", f"creator fee payout refused: {e}")
                return
            rpc.send_transaction(s["tx"])
            from ..execution.broker_live import await_confirmation
            st, _ = await_confirmation(rpc, s["signature"], None)
            if st == "confirmed":
                with transaction() as conn:
                    conn.execute("INSERT INTO arena_money (kind, status, sol, tx) VALUES ('fees','done',%s,%s)", (s["gain"] / 1e9, s["signature"]))
                record_event("info", "arena", f"creator fees: {s['gain'] / 1e9:.4f} SOL to the treasury", {"tx": s["signature"]})

    # ---- buyback
    def buyback(self, mint: str, day) -> None:
        d0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
        with transaction() as conn:
            fc = get(conn, "arena_fee_config")
            if fc.get("mint") != mint or not fc.get("names_us"):
                return                                     # not proven to be our coin
            r = conn.execute("SELECT id, status FROM arena_money WHERE kind = 'buyback' AND day = %s", (day,)).fetchone()
            if r and r["status"] != "failed":
                return
            pnl = float(conn.execute("SELECT COALESCE(sum(realized_sol), 0) AS p FROM positions WHERE book = 'live' AND status = 'closed' AND closed_at >= %s AND closed_at < %s",
                                     (d0, d0 + timedelta(days=1))).fetchone()["p"])
            spend = pnl * BUYBACK_SHARE
            if spend < BUYBACK_MIN_SOL:
                return
            # written before anything is sent: a crash in between leaves the day marked, never bought twice
            mid = r["id"] if r else conn.execute("INSERT INTO arena_money (kind, day, status, sol) VALUES ('buyback',%s,'sending',%s) RETURNING id", (day, spend)).fetchone()["id"]
            conn.execute("UPDATE arena_money SET status = 'sending', ts = now() WHERE id = %s", (mid,))
        broker = live_first.mirror("sol").broker
        with self.quiet():
            free = int(broker.rpc.get_balance(broker.pubkey)) / 1e9 - config.GAS_RESERVE_SOL
            spend = min(spend, free, float(os.environ.get("SIGNER_MAX_BUY_SOL") or 1.0))
            if spend < BUYBACK_MIN_SOL:
                status, res, note = "failed", None, "not enough free SOL"
            else:
                with transaction() as conn:
                    res = broker.swap(conn, decision_id=None, book="buyback", side="buy", mint=mint, amount_in=int(spend * 1e9), slippage_bps=300, max_slippage_bps=1200, step_bps=300)
                    if res.ok:
                        rails.record_withdrawal(conn, {"buyback": spend, "tx": res.signature})   # spent on purpose: not a drawdown
                never_sent = res.status in ("order_error", "sign_refused", "sign_error", "unsent", "price_ran", "failed_on_chain", "expired")
                if not res.ok and not never_sent:            # it may have landed: count it as spent, so it never trips the drawdown stop
                    with transaction() as conn:
                        rails.record_withdrawal(conn, {"buyback": spend, "tx": res.signature, "unclear": True})
                status, note = ("done", None) if res.ok else ("failed" if never_sent else "unclear", res.error)
        with transaction() as conn:
            conn.execute("UPDATE arena_money SET status = %s, sol = %s, tokens = %s, tx = %s, note = %s, ts = now() WHERE id = %s",
                         (status, spend, res.token_delta if res else None, res.signature if res else None, (note or "")[:200] or None, mid))
        record_event("info" if status == "done" else "warning", "arena", f"buyback of {day}: {status}, {spend:.4f} SOL", {"tx": res.signature if res else None})

    # ---- helpers
    @staticmethod
    def rpc():
        from ..chain.rpc import HttpSolanaRpc
        return HttpSolanaRpc()

    @staticmethod
    def quiet():
        """The trading worker's own lock: no swap is between its fill and its booking while the wallet's SOL moves."""
        return live_first.mirror("sol").worker.busy
