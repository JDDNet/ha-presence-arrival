"""What past Journeys teach (ADR 0011).

Only arrived and dropped Journeys count. Learning is ready after `learn_after` of them
and corrects three things: what a Certainty means, how far off the services' times are
for each Resident and Travel mode, and how long a Travel mode waits before a Journey is dropped.
"""

from dataclasses import dataclass, field

CALIB_BINS = 5
BIN_WIDTH = 20


@dataclass(frozen=True)
class JourneyRecord:
    """A finished Journey: how it ended and what it taught.

    err: minutes later than the service's Estimated arrival (arrived only).
    under: longest minutes spent under the stop Certainty (arrived only).
    cs: the Certainty before correction, sampled along the way.
    """

    who: str
    mode: str
    out: str  # "arrived", "dropped" or "cut"
    err: float | None = None
    under: float | None = None
    cs: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Learned:
    """What the record says: n and ready, the Certainty calibration, bias and waits."""

    n: int = 0
    ready: bool = False
    # Certainty in bins of 20 (0..4): [arrived, all] Journeys that sampled it.
    calib: dict[int, tuple[int, int]] = field(default_factory=dict)
    # Median minutes late per (Resident, Travel mode), with 3 or more arrived Journeys.
    bias: dict[tuple[str, str], float] = field(default_factory=dict)
    # Minutes to wait under the stop Certainty per Travel mode, with 3 or more arrived Journeys.
    dwell: dict[str, int] = field(default_factory=dict)


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    half = len(ordered) // 2
    return ordered[half] if len(ordered) % 2 else (ordered[half - 1] + ordered[half]) / 2


def learn(
    journeys: list[JourneyRecord], learn_after: int = 20, dwell_min: int = 5, dwell_max: int = 30
) -> Learned:
    """Learn from the record, oldest first."""
    counted = [j for j in journeys if j.out in ("arrived", "dropped")]
    calib = {b: (0, 0) for b in range(CALIB_BINS)}
    for j in counted:
        for raw in j.cs:
            b = min(CALIB_BINS - 1, int(raw // BIN_WIDTH))
            arrived, total = calib[b]
            calib[b] = (arrived + (j.out == "arrived"), total + 1)
    arrived_js = [j for j in counted if j.out == "arrived"]
    bias: dict[tuple[str, str], float] = {}
    for key in {(j.who, j.mode) for j in arrived_js}:
        errs = [j.err for j in arrived_js if (j.who, j.mode) == key and j.err is not None]
        if len(errs) >= 3:
            bias[key] = round(_median(errs), 1)
    dwell: dict[str, int] = {}
    for mode in {j.mode for j in arrived_js}:
        unders = [j.under for j in arrived_js if j.mode == mode and j.under is not None]
        if len(unders) >= 3:
            dwell[mode] = max(dwell_min, min(dwell_max, round(max(unders) + 2)))
    return Learned(len(counted), len(counted) >= learn_after, calib, bias, dwell)
