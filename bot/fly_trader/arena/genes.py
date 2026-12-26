"""What makes one fly different from the next. All flies share the same mapped brain and the same trained starting weights;
a fly's genes are the settings below, plus what its ``birth`` seed draws: how strongly it senses each market signal and small
inborn differences in its synapses."""
from __future__ import annotations

from dataclasses import asdict, dataclass

STEP = {"slow": 1e-2, "steady": 3e-2, "fast": 1e-1}       # the most one closed trade may change the plastic synapses (share of their norm)
RATE = {"slow": 0.02, "steady": 0.08, "fast": 0.25}       # the share of a prediction error one trade corrects
NERVE = {"low": 6, "medium": 12, "high": 24}              # how many of a day's coins its buy line aims to let through
DIET = {"everything": ("ev", "capitulation"), "sell-offs": ("capitulation",), "any minute": ("ev",)}


@dataclass(frozen=True)
class Genes:
    learns: str          # slow | steady | fast
    memory_days: int     # half-life of what it learned
    nerve: str           # low | medium | high
    diet: str            # which setups it looks at
    hold_min: int        # how long it holds a coin
    birth: int           # seed of its inborn senses and synapses

    def public(self) -> dict:
        return asdict(self)


FLIES: dict[int, Genes] = {
    1: Genes("steady", 7, "medium", "everything", 240, 101),
    2: Genes("fast", 1, "high", "sell-offs", 120, 102),
    3: Genes("slow", 30, "low", "everything", 240, 103),
    4: Genes("fast", 3, "medium", "sell-offs", 240, 104),
    5: Genes("fast", 7, "high", "any minute", 180, 105),
    6: Genes("slow", 3, "low", "sell-offs", 240, 106),
    7: Genes("steady", 1, "medium", "any minute", 120, 107),
    8: Genes("steady", 30, "high", "everything", 180, 108),
}


def book_of(fly_id: int) -> str:
    return f"paper_fly_{fly_id:02d}"


def label(fly_id: int) -> str:
    return f"FLY-{fly_id:02d}"
