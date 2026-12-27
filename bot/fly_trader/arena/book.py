"""The arena's book on the minute engine: every fly senses the minute its own way and thinks on the same connectome.

Each minute every fly sends the eligible coins through the shared FlyNet (one set of weights in memory, one pass per fly):
its inputs scaled by its own inborn senses, the result read through its own KC→MBON synapses (``brain/plastic.PlasticBank``:
the bootstrap weights + its inborn differences + what it learned). Every fly trades its own paper book by fly-trader's own rules, costs and drawdown halt (agent/paper_trading.py).
Each closed paper trade is one lesson: its return after fees teaches the synapses that were active when the fly bought.

Live money first (CLAUDE.md): while a fly holds the treasury the book is ``LIVE``: ``on_minute`` scores, plans that fly and
sends the wallet's orders; every paper booking, the other flies and the learning wait for ``after_minute``."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import threading
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import torch

from .. import config
from ..agent import live_first, paper_trading, rails
from ..brain import activity, plastic
from ..db.apilog import record_event
from ..db.connection import transaction
from ..execution import ledger
from ..execution.broker_paper import PaperBroker
from ..train import fly_selector
from ..train.decisions import X_COLS
from . import genes as G
from . import treasury

log = logging.getLogger(__name__)
MODEL = "fly_20261202T094515Z.pt"
MODEL_SHA = "667947e766b2f7a023cfb8cf40addf6ba34c48a3b4238c3f5a74d7224780753d"
SENSES = 0.2                  # spread of the inborn sensitivity to each market signal (0.2: two flies share about a third of their top picks)
INBORN = 0.35                 # spread of the inborn synapse differences, as a share of each synapse
LINE_WINDOW_S = 86400.0       # a fly's buy line follows the last day's scores
LINE_MIN_S = 3600.0       # until it has seen this much it uses the trained line
LINE_EVERY_S = 600.0
STATE = config.DATA_DIR / "arena" / "state.pt"
BRAIN = config.DATA_DIR / "arena" / "brain.bin"


class InbornBank(plastic.PlasticBank):
    """A PlasticBank whose resting state is the fly's inborn synapses instead of the bootstrap's: memories fade back to it."""

    def __init__(self, net, g: G.Genes):
        super().__init__(net, [(G.RATE[g.learns], float(g.memory_days))], fly_selector.SCALE, step_cap=G.STEP[g.learns],
                         learn=net.learn.cpu().numpy(), read=net.read.cpu().numpy())
        rng = torch.Generator().manual_seed(g.birth)
        d = torch.randn(self.w0.shape, generator=rng).to(self.dev) * INBORN * self.w0
        self.inborn = (torch.maximum(torch.minimum(d, 2.0 * self.w0), -self.w0) * self.mask)[None]
        self.D = self.inborn.clone()

    def decay_to(self, t: float) -> None:
        if self.t_last is not None and t > self.t_last:
            f = torch.pow(2.0, -(t - self.t_last) / self.half_life_s)
            self.D = self.inborn + (self.D - self.inborn) * f[:, None, :]
        self.t_last = t if self.t_last is None else max(self.t_last, t)

    def learned(self) -> float:
        return float(torch.linalg.norm(self.D - self.inborn)) / max(self.w0_norm, 1e-30)


class Fly:
    def __init__(self, fid: int, g: G.Genes, net, nu: float | None):
        self.id, self.genes, self.book = fid, g, G.book_of(fid)
        self.bank = InbornBank(net, g); self.bank.nu = float(nu or 1.0)
        self.broker = PaperBroker(self.book); self.beat_no = 0; self.lessons = 0
        self.line: float | None = None; self.line_at = 0.0
        self.seen: deque = deque()                    # (epoch s, mint, score): the last day's best score per coin and hour
        self.tags: dict[int, tuple] = {}              # entry decision -> what its brain looked like when it bought
        self.run_id: str | None = None
        self.gain: np.ndarray | None = None           # its senses: one gain per market signal (ArenaBook sets it)

    def observe(self, t: float, mints: list, scores: np.ndarray) -> None:
        for m, s in zip(mints, scores):
            if np.isfinite(s):
                self.seen.append((t, m, float(s)))
        while self.seen and self.seen[0][0] < t - LINE_WINDOW_S:
            self.seen.popleft()

    def set_line(self, t: float, trained: float) -> float:
        """The buy line that would have let ``nerve`` different coins a day through over the last day."""
        if self.line is not None and t - self.line_at < LINE_EVERY_S:
            return self.line
        span = t - self.seen[0][0] if self.seen else 0.0
        if span < LINE_MIN_S:
            self.line = trained
        else:
            best: dict[str, float] = {}
            for _, m, s in self.seen:
                best[m] = max(s, best.get(m, -math.inf))
            v = np.sort(np.fromiter(best.values(), float))[::-1]
            n = max(1, int(round(G.NERVE[self.genes.nerve] * span / 86400.0)))
            self.line = float(v[min(n, len(v)) - 1])
        self.line_at = t
        return self.line


class ArenaBook:
    name, chain = "arena", "sol"

    def __init__(self, live: bool = False, model_path: Path | None = None, flies: dict[int, G.Genes] | None = None):
        path = Path(model_path or config.REPO_ROOT / "models" / "policies" / MODEL)
        if hashlib.sha256(path.read_bytes()).hexdigest() != MODEL_SHA:
            raise RuntimeError("the fly's brain file does not match its pinned hash")
        self.fly = fly_selector.load(str(path)); self.names = list(self.fly.strategies)
        self.idx = np.asarray([X_COLS.index(c) for c in self.fly.cols], dtype=int)
        nu = (getattr(self.fly, "plastic_init", None) or {}).get("nu")
        self.flies = [Fly(i, g, self.fly.net, nu) for i, g in (flies or G.FLIES).items()]
        sc = self.fly.scaler; self.center = np.asarray(sc.center, np.float64); self.scale = np.asarray(sc.scale, np.float64)
        for f in self.flies:
            f.gain = 1.0 + np.random.default_rng(f.genes.birth).normal(0.0, SENSES, len(self.idx)).clip(-0.95, 2.0)
        self.live = bool(live); self.LIVE = False; self.done = False; self.holder: int | None = None
        self._phase: dict | None = None; self.lock = threading.Lock(); self.saved_at = 0.0; self.dirty = False
        with transaction() as conn:
            treasury.ensure_tables(conn)
            for f in self.flies:
                f.run_id = str(uuid.uuid4())
                conn.execute("INSERT INTO runs (run_id, kind, config, status) VALUES (%s,'arena',%s,'running')", (f.run_id, json.dumps({"fly": f.id, "genes": f.genes.public()})))
            self.holder = treasury.holder(conn)
        self._load(); self._sync()
        record_event("info", "arena", f"arena open: {len(self.flies)} flies on one brain", {"flies": [f.id for f in self.flies], "live": self.live})

    @property
    def run_id(self) -> str:
        return next((f.run_id for f in self.flies if f.id == self.holder), self.flies[0].run_id)

    # ---- the engine's interface
    def maybe_reload(self) -> bool:
        return False

    def on_bars(self, t_start: float, bars: dict) -> None:
        pass

    def wants_history(self) -> bool:
        return any(not f.seen for f in self.flies)

    def read_history(self, hist: list) -> None:
        """A new fly scores the day before it opened (``hist``: end of minute, coins, features), so its buy line knows what a
        day looks like from its first minute. Nothing is bought and nothing is learned."""
        new = [f for f in self.flies if not f.seen]; t0 = datetime.now(timezone.utc)
        for a in range(0, len(hist), 12):
            part = hist[a:a + 12]; ctx = SimpleNamespace(X=np.concatenate([x for _, _, x in part]), mints=[m for _, ms, _ in part for m in ms])
            sc = self._score(ctx)
            for f in new:
                V = self._read(ctx, f, sc)[0]; i = 0
                for t, ms, _ in part:
                    f.observe(t, ms, V[i:i + len(ms)]); i += len(ms)
        self.dirty = True
        record_event("info", "arena", f"{len(new)} flies read the past day: {sum(len(m) for _, m, _ in hist)} coin-minutes in {(datetime.now(timezone.utc) - t0).total_seconds():.0f} s")

    def open_mints(self, conn) -> set[str]:
        rows = conn.execute("SELECT DISTINCT mint FROM positions WHERE status = 'open' AND (book = 'live' OR book LIKE 'paper_fly_%%')").fetchall()
        return {r["mint"] for r in rows}

    def finish(self) -> None:
        self._save()
        with transaction() as conn:
            for f in self.flies:
                conn.execute("UPDATE runs SET ended_at = now(), status = 'finished' WHERE run_id = %s", (f.run_id,))

    # ---- scoring
    def _score(self, ctx) -> dict:
        """The minute's rows and which setups each fires; each fly's own scores are added by ``_read``."""
        n = len(ctx.mints)
        return {"n": n, "trig": self.fly.triggers(ctx.X, X_COLS) if n else None, "by": {}, "H": None}

    def _read(self, ctx, f: Fly, sc: dict) -> tuple:
        """(score per row, strategy per row, and what a lesson needs) of one fly."""
        if f.id in sc["by"]:
            return sc["by"][f.id]
        n = sc["n"]; V = np.full(n, -np.inf); S = np.full(n, -1)
        if not n:
            return V, S, None, None, None
        X = (self.center + (np.asarray(ctx.X[:, self.idx], np.float64) - self.center) * f.gain).astype(np.float32)
        with torch.no_grad():
            Y, u0, k, H = self.fly.parts_all_h(X)
            if sc["H"] is None:
                sc["H"] = H.float().mean(0)            # what the website draws: the first fly to think this minute (the treasury's, when one holds it)
            for name in G.DIET[f.genes.diet]:
                if name not in self.names:
                    continue
                j = self.names.index(name); loc = np.flatnonzero(sc["trig"][:, j])
                if not len(loc):
                    continue
                li = torch.as_tensor(loc, device=Y.device)
                p, _ = f.bank.predict(Y[li, j], u0[li], k[li], s=np.full(len(loc), j))
                v = p[0].float().cpu().numpy(); better = v > V[loc]
                V[loc[better]] = v[better]; S[loc[better]] = j
        out = sc["by"][f.id] = (V, S, Y, u0, k)
        return out

    def _plan(self, ctx, f: Fly, sc: dict) -> dict:
        n = sc["n"]; t = ctx.m1_epoch
        V, S, Y, u0, k = self._read(ctx, f, sc)
        line = f.set_line(t, min((self.fly.line_for(s, "sol") for s in G.DIET[f.genes.diet] if s in self.names), default=0.2))
        f.observe(t, ctx.mints, V); f.beat_no += 1; hold = f.genes.hold_min * 60.0
        rows = paper_trading.Rows(holds=np.full(n, hold), strategies=np.array([self.names[j] if j >= 0 else None for j in S], dtype=object))
        plan = paper_trading.plan_minute(ctx, book=f.book, run_id=f.run_id, beat_no=f.beat_no, broker=f.broker, kind="fly", mints=ctx.mints, infos=ctx.infos,
                                         scores=V, threshold=line, table=None, horizon_s=hold, flat=True, rows=rows)
        at = {m: i for i, m in enumerate(ctx.mints)}
        for did, m, _i, _a, _h, _s, add in plan["buys"]:
            i = at[m]
            if not add:
                j = int(S[i])
                f.tags[int(did)] = (Y[i, j].detach().float().cpu(), u0[i].detach().float().cpu(), k[i].detach().to_sparse().cpu(), j); self.dirty = True
        return plan

    def _learn(self, conn, f: Fly, now: float) -> int:
        """Each closed paper trade teaches the fly once, with what it made after fees."""
        if not f.tags:
            return 0
        rows = conn.execute("SELECT entry_decision_id AS d, status, realized_sol / NULLIF(cost_sol, 0) AS r FROM positions WHERE book = %s AND entry_decision_id = ANY(%s)",
                            (f.book, list(f.tags))).fetchall()
        known = {int(r["d"]) for r in rows}
        for d in [d for d in f.tags if d not in known]:       # its buy never booked
            f.tags.pop(d)
        done = [r for r in rows if r["status"] == "closed" and r["r"] is not None]
        for r in done:
            y, u, k, j = f.tags.pop(int(r["d"]))
            tag = plastic.Tags([(now, "", self.names[j])], np.array([now]), y[None], u[None], k.to_dense()[None], torch.ones(1, 1), np.array([j]))
            f.bank.update(tag, torch.tensor([float(r["r"])]), now); f.lessons += 1; self.dirty = True
        return len(done)

    # ---- a minute
    def _sync(self) -> None:
        self.LIVE = bool(self.live and self.holder is not None and live_first.signing_refused("sol") is None)

    def on_minute(self, ctx) -> dict:
        sc = self._score(ctx)
        ph = self._phase = {"m1": ctx.m1, "sc": sc, "plan": None, "live": None}
        if self.LIVE:
            f = next(x for x in self.flies if x.id == self.holder)
            if ctx.trade and ctx.fresh:
                ph["plan"] = self._plan(ctx, f, sc); ph["live"] = self._go_live(ctx, f, ph["plan"])
            return {"eligible": sc["n"], "live": ph["live"]}
        return self._rest(ctx)

    def after_minute(self, ctx) -> dict:
        if self._phase is None or self._phase["m1"] != ctx.m1:
            return {}
        return self._rest(ctx)

    def _go_live(self, ctx, f: Fly, plan: dict) -> dict:
        try:
            with ctx.conn.transaction():
                m = live_first.mirror("sol", max(x.genes.hold_min for x in self.flies) * 60.0); m.mirror_book = f.book
                return m.minute(ctx, run_id=f.run_id, beat_id=plan["beat_id"], entries=plan["entries"], rebuy=plan["rebuy"], line=f.line or 0.0, table=None)
        except Exception as e:
            log.exception("live minute %s failed; the paper minute stands", ctx.m1.isoformat())
            record_event("error", "arena", f"live minute failed: {type(e).__name__}: {str(e)[:160]}")
            return {"stage": f"failed: {type(e).__name__}"}

    def _rest(self, ctx) -> dict:
        ph, self._phase = self._phase, None; conn = ctx.conn; sc = ph["sc"]; stats: dict = {}
        now = ctx.m1_epoch
        if ctx.trade and ctx.fresh:
            for f in self.flies:
                try:
                    with conn.transaction():
                        plan = ph["plan"] if ph["plan"] is not None and f.id == self.holder else self._plan(ctx, f, sc)
                        st = paper_trading.book_minute(ctx, plan)
                        stats[f.id] = {"wealth": st["wealth"], "open": st["open"], "picks": st["picks"], "learned": self._learn(conn, f, now)}
                        if ph["live"] is not None and f.id == self.holder and (m := live_first.mirror_of("sol")) is not None:
                            m.after(conn, ctx, run_id=f.run_id, beat_id=st["beat_id"])
                except Exception:
                    log.exception("%s: minute %s failed", G.label(f.id), ctx.m1.isoformat())
                    record_event("error", "arena", f"{G.label(f.id)}: minute failed", {"minute": ctx.m1.isoformat()})
            with conn.transaction():
                treasury.unhalt_rested(conn, self.flies, ctx.m1)
                self.holder = treasury.review(conn, self.flies, ctx.m1, self.holder)
            self._sync()
        if sc["H"] is not None:
            self._write_brain(sc["H"])
        treasury.put(conn, "arena_status", {"minute": ctx.m1.isoformat(), "coins_traded": len(ctx.agg), "eligible": sc["n"], "fresh": bool(ctx.fresh), "trading": bool(ctx.trade and ctx.fresh),
                                            "holder": self.holder, "live": self.LIVE, "flies": {str(f.id): {"line": f.line, "lessons": f.lessons, "learned": f.bank.learned()} for f in self.flies}})
        if self.dirty or now - self.saved_at > 1800:
            self._save(); self.saved_at = now
        return {"eligible": sc["n"], "flies": stats, "holder": self.holder}

    # ---- files
    def _write_brain(self, H) -> None:
        try:
            BRAIN.parent.mkdir(parents=True, exist_ok=True); tmp = BRAIN.with_suffix(".tmp")
            tmp.write_bytes(activity.quantise(H).tobytes()); os.replace(tmp, BRAIN)
        except Exception:
            log.exception("brain activity not written")

    def _save(self) -> None:
        with self.lock:
            STATE.parent.mkdir(parents=True, exist_ok=True); tmp = STATE.with_suffix(".tmp")
            torch.save({str(f.id): {"genes": f.genes.public(), "bank": f.bank.state(), "lessons": f.lessons, "line": f.line, "line_at": f.line_at, "seen": list(f.seen),
                                    "tags": {str(d): (y, u, k.to_dense(), j) for d, (y, u, k, j) in f.tags.items()}} for f in self.flies}, tmp)
            os.replace(tmp, STATE); self.dirty = False

    def _load(self) -> None:
        if not STATE.exists():
            return
        try:
            s = torch.load(STATE, map_location="cpu", weights_only=True)
        except Exception:
            log.exception("arena state unreadable: every fly starts from its inborn synapses"); return
        for f in self.flies:
            v = s.get(str(f.id))
            if v and v["genes"] == f.genes.public():
                f.bank.load_state(v["bank"]); f.lessons, f.line, f.line_at = v["lessons"], v["line"], v["line_at"]; f.seen = deque(tuple(x) for x in v["seen"])
                f.tags = {int(d): (y, u, k.to_sparse(), j) for d, (y, u, k, j) in v["tags"].items()}


def admit(engine, live: bool) -> list:
    """agent/minute_engine.main's admission: the arena's one book, once."""
    return [] if engine.has_book("arena") else [ArenaBook(live=live)]
