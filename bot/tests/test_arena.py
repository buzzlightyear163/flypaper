"""FLYPAPER's own rules: who gets the treasury, what the wallet signs for fees, and buybacks that happen at most once a day."""
import base64
import json
import uuid
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from solders.instruction import AccountMeta, Instruction
from solders.message import MessageV0
from solders.hash import Hash
from solders.signature import Signature
from solders.transaction import VersionedTransaction

from fly_trader import config
from fly_trader.agent import handover, live_first, rails
from fly_trader.arena import genes as G, treasury
from fly_trader.db.connection import transaction
from fly_trader.signer import policy
from fly_trader.signer.policy import TOKEN, PolicyError
from test_signer import BH, ME, MEME, OTHER, FakeRpc, signer, token_data, wallet

PAYOUT = json.loads((Path(__file__).parent / "fixtures" / "pump_payout.json").read_text())["tx"]
T0 = datetime(2026, 12, 27, 0, 1, tzinfo=timezone.utc)
FLIES = [SimpleNamespace(id=i, book=G.book_of(i)) for i in (1, 2, 3)]
CA = "So11111111111111111111111111111111111111112"


# ---- the wallet's signature on a fee payout
def test_a_real_payout_that_pays_us_is_signed():
    r = FakeRpc(); wallet(r, meme=5); r.post[ME] = {**r.acc[ME], "lamports": r.acc[ME]["lamports"] + 40_000_000}
    out = signer(r).sign_payout(PAYOUT, 5_000_000)
    assert out["gain"] == 40_000_000
    tx = VersionedTransaction.from_bytes(base64.b64decode(out["tx"])); tx.verify_and_hash_message()


@pytest.mark.parametrize("lamports, meme, why", [(-1, 5, "below"), (1000, 5, "below"), (40_000_000, 4, "token balance")])
def test_a_payout_that_costs_us_is_refused(lamports, meme, why):
    r = FakeRpc(); wallet(r, meme=5); r.post[ME] = {**r.acc[ME], "lamports": r.acc[ME]["lamports"] + lamports}
    r.post[policy.ata(ME, MEME)] = {"lamports": 2_039_280, "owner": TOKEN, "data": token_data(MEME, ME, meme)}
    with pytest.raises(PolicyError, match=why):
        signer(r).sign_payout(PAYOUT, 5_000_000)


def test_a_payout_that_calls_anything_else_is_refused():
    r = FakeRpc(); wallet(r); r.post[ME] = {**r.acc[ME], "lamports": 10**12}
    for prog in (TOKEN, policy.SYSTEM, OTHER):
        msg = MessageV0.try_compile(ME, [Instruction(prog, b"\x03", [AccountMeta(ME, True, True)])], [], Hash.from_string(BH))
        with pytest.raises(PolicyError, match="only pump.fun"):
            signer(r).sign_payout(base64.b64encode(bytes(VersionedTransaction.populate(msg, [Signature.default()]))).decode(), 1)


# ---- who gets the wallet
@pytest.fixture()
def clean(monkeypatch):
    monkeypatch.setattr(config, "CAPITAL_SOL", 1.0)

    def wipe():
        with transaction() as c:
            treasury.ensure_tables(c)
            c.execute("DELETE FROM positions WHERE book = 'live' OR book LIKE 'paper_fly_%%'"); c.execute("DELETE FROM wealth_marks WHERE book = 'live' OR book LIKE 'paper_fly_%%'")
            c.execute("DELETE FROM arena_picks"); c.execute("DELETE FROM arena_money"); c.execute("DELETE FROM book_state"); c.execute("DELETE FROM circuit_events")
            c.execute("DELETE FROM ui_settings WHERE key LIKE 'arena%%' OR key = 'handover'")
    wipe(); yield; wipe()


def day_of(c, fly, closed, wealth, at=T0):
    b = G.book_of(fly)
    for k in range(closed):
        c.execute("INSERT INTO positions (book, mint, opened_at, closed_at, qty, cost_sol, realized_sol, status) VALUES (%s,%s,%s,%s,1,0.1,0.01,'closed')",
                  (b, f"M{k}", at - timedelta(hours=5), at - timedelta(hours=1)))
    c.execute("INSERT INTO wealth_marks (beat_id, book, ts, wealth, drawdown) VALUES (%s,%s,%s,%s,0)", (uuid.uuid4().int % 10**12, b, at, wealth))


def test_nobody_gets_the_wallet_before_twenty_closed_trades(clean):
    with transaction() as c:
        day_of(c, 1, 19, 1.5)
        assert treasury.review(c, FLIES, T0, None) is None and handover.state(c, "sol") is None
        day_of(c, 1, 1, 1.5)
        assert treasury.review(c, FLIES, T0 + timedelta(minutes=1), None) == 1       # the first pick does not wait for midnight


def test_the_best_day_wins_once_a_day_and_a_losing_day_rests(clean):
    with transaction() as c:
        day_of(c, 1, 25, 1.05); day_of(c, 2, 25, 1.20); day_of(c, 3, 5, 2.0)            # 3 has not passed the gate
        assert treasury.review(c, FLIES, T0, None) == 2
        day_of(c, 1, 0, 1.9, T0 + timedelta(hours=3))
        assert treasury.review(c, FLIES, T0 + timedelta(hours=3), 2) == 2                # not again the same day
        n = T0 + timedelta(days=1)
        for f in (1, 2):
            day_of(c, f, 2, 0.9, n)
        assert treasury.review(c, FLIES, n, 2) is None
        assert handover.state(c, "sol")["fly"] is None and handover.state(c, "sol")        # still on record: what the wallet holds is sold on schedule


def test_a_halted_fly_is_never_picked(clean):
    with transaction() as c:
        day_of(c, 1, 25, 1.05); day_of(c, 2, 25, 1.20)
        c.execute("INSERT INTO book_state (book, halted) VALUES (%s, true)", (G.book_of(2),))
        assert treasury.review(c, FLIES, T0, None) == 1


# ---- buybacks
class Broker:
    pubkey = "PK"

    def __init__(self, results):
        self.results, self.sent, self.rpc = list(results), [], SimpleNamespace(get_balance=lambda _pk: 5 * 10**9)

    def swap(self, conn, **kw):
        self.sent.append(kw); st = self.results.pop(0)
        return SimpleNamespace(ok=st == "ok", status=st, error=None, signature="SIG", token_delta=77)


def money(monkeypatch, results):
    b = Broker(results); m = treasury.Money(None)
    monkeypatch.setattr(live_first, "mirror", lambda *_a: SimpleNamespace(broker=b, worker=SimpleNamespace(busy=nullcontext())))
    return m, b


def live_profit(c, sol, names_us=True):
    c.execute("INSERT INTO positions (book, mint, opened_at, closed_at, qty, cost_sol, realized_sol, status) VALUES ('live','M',%s,%s,1,1,%s,'closed')", (T0, T0 + timedelta(hours=2), sol))
    treasury.put(c, "arena_fee_config", {"mint": CA, "names_us": names_us})


def test_half_the_profit_buys_back_once(clean, monkeypatch):
    m, b = money(monkeypatch, ["ok", "ok"])
    with transaction() as c:
        live_profit(c, 0.4)
    m.buyback(CA, T0.date()); m.buyback(CA, T0.date())
    assert len(b.sent) == 1 and b.sent[0]["amount_in"] == 200_000_000 and b.sent[0]["mint"] == CA
    with transaction() as c:
        assert c.execute("SELECT status, tx FROM arena_money").fetchone() == {"status": "done", "tx": "SIG"}
        assert rails.kill_rebase_at(c) is not None                                        # money spent on purpose is not a drawdown


@pytest.mark.parametrize("profit, ours", [(-0.4, True), (0.01, True), (0.4, False)])
def test_no_profit_or_not_our_coin_buys_nothing(clean, monkeypatch, profit, ours):
    m, b = money(monkeypatch, ["ok"])
    with transaction() as c:
        live_profit(c, profit, ours)
    m.buyback(CA, T0.date())
    assert not b.sent


def test_an_order_that_never_left_is_tried_again_an_unclear_one_never(clean, monkeypatch):
    m, b = money(monkeypatch, ["order_error", "unknown", "ok"])
    with transaction() as c:
        live_profit(c, 0.4)
    for _ in range(4):
        m.buyback(CA, T0.date())
    assert len(b.sent) == 2


# ---- the arena on the engine, with a fly on the wallet
def test_only_the_holder_trades_the_wallet_and_goes_first(clean, monkeypatch):
    import numpy as np
    import torch
    from fly_trader.arena import book as B
    monkeypatch.setattr(live_first, "signing_refused", lambda _c: None)
    calls = []

    class Mirror:
        mirror_book = None

        def minute(self, ctx, **kw):
            calls.append(("live", self.mirror_book, len(kw["entries"]))); return {"stage": "trading live"}

        def after(self, *_a, **_k):
            calls.append(("after",))
    mir = Mirror(); monkeypatch.setattr(live_first, "mirror", lambda *_a: mir); monkeypatch.setattr(live_first, "mirror_of", lambda _c: mir)
    monkeypatch.setattr(B, "STATE", Path("/nonexistent/arena/state.pt")); monkeypatch.setattr(B.ArenaBook, "_save", lambda self: None); monkeypatch.setattr(B.ArenaBook, "_write_brain", lambda self, H: None)
    with transaction() as c:
        handover.record(c, {"fly": 2}, "sol")
        c.execute("INSERT INTO arena_picks (at, day, fly) VALUES (%s,%s,2)", (T0, T0.date()))
    a = B.ArenaBook(live=True); assert a.LIVE and a.holder == 2
    n = 3; k = torch.zeros(n, a.fly.net.n_kc); k[:, :50] = 0.3
    monkeypatch.setattr(a, "_score", lambda ctx: {"n": n, "H": None, "by": {f.id: (np.array([0.5, 0.01, -np.inf]), np.array([0, 0, -1]), torch.ones(n, 2), torch.zeros(n, 96), k) for f in a.flies}})
    orig = a._plan; monkeypatch.setattr(a, "_plan", lambda ctx, f, sc: (calls.append(("plan", f.id)), orig(ctx, f, sc))[1])
    info = {"pool": "P", "resq": 300.0, "price": 1e-6, "mcap": 1000.0, "decimals": 6, "program_label": "Pump.fun Amm", "age_h": 9.0, "creator_heavy": False}
    with transaction() as c:
        ctx = SimpleNamespace(conn=c, m1=T0, m1_epoch=T0.timestamp(), agg={}, X=np.zeros((n, 1)), infos=[dict(info)] * n, mints=["AR1", "AR2", "AR3"], bars={}, prices={"AR1": 1e-6}, resqs={"AR1": 300.0},
                              fees={}, fresh=True, trade=True, engine=None, market=None, lag_s=5.0, last_resq=lambda m: 300.0, mcap=lambda m, p: 1000.0, fee=lambda m: 0.003, cost_label=lambda m, l: l, high=lambda m: None)
        a.on_minute(ctx)
        assert calls == [("plan", 2), ("live", "paper_fly_02", 1)]                       # its orders before any other fly's work
        assert c.execute("SELECT count(*) AS n FROM positions WHERE book LIKE 'paper_fly_%%'").fetchone()["n"] == 0
        a.after_minute(ctx)
        assert ("after",) in calls and sum(x[0] == "plan" for x in calls) == 8
        assert c.execute("SELECT count(*) AS n FROM positions WHERE mint = 'AR1' AND status = 'open'").fetchone()["n"] == 8
        c.execute("DELETE FROM decisions WHERE mint LIKE 'AR_'")
        # the trade closes: that fly, and only it, learns once
        c.execute("UPDATE positions SET status = 'closed', closed_at = now(), realized_sol = -0.05 WHERE mint = 'AR1' AND book = 'paper_fly_01'")
        f1, f2 = a.flies[0], a.flies[1]; before = f2.bank.D.clone()
        assert a._learn(c, f1, T0.timestamp()) == 1 and f1.lessons == 1 and f1.bank.learned() > 0
        assert a._learn(c, f2, T0.timestamp()) == 0 and torch.equal(f2.bank.D, before)
