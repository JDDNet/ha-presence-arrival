"""What past Journeys teach (ADR 0011): plain-Python logic, no Home Assistant."""

from custom_components.presence_arrival.logic.learning import JourneyRecord, learn


def rec(who: str, mode: str, out: str, err: float | None, under: float | None, cs: list[int]):
    return JourneyRecord(who=who, mode=mode, out=out, err=err, under=under, cs=cs)


def test_learn_from_journeys() -> None:
    journeys = (
        [
            rec("Jacob", "Driving", "arrived", e, u, [80, 85])
            for e, u in [(4, 3), (5, 6), (6, 2), (5, 1), (3, 4)]
        ]
        + [rec("Clara", "Walking", "dropped", None, None, [75])] * 10
        + [rec("Clara", "Walking", "arrived", 1, 9, [55])] * 5
        + [rec("Jacob", "Driving", "cut", None, None, [90])] * 5
    )
    learned = learn(journeys, learn_after=20)
    assert learned.n == 20  # the cut ones don't count
    assert learned.ready
    assert learned.bias == {("Jacob", "Driving"): 5, ("Clara", "Walking"): 1}
    assert learned.dwell == {"Driving": 8, "Walking": 11}
    assert learned.calib[4] == (10, 10)  # 80-85 all arrived
    assert learned.calib[3] == (0, 10)  # 75: all dropped
    assert learned.calib[2] == (5, 5)


def test_not_ready_before_learn_after() -> None:
    journeys = [rec("Jacob", "Driving", "arrived", 4, 3, [80])] * 19
    assert not learn(journeys, learn_after=20).ready
    assert learn([*journeys, journeys[0]], learn_after=20).ready


def test_a_bias_or_wait_needs_three_Journeys() -> None:
    journeys = [rec("Jacob", "Driving", "arrived", 4, 3, [80])] * 2
    learned = learn(journeys, learn_after=1)
    assert learned.bias == {}
    assert learned.dwell == {}


def test_median_of_an_even_count_and_dwell_limits() -> None:
    journeys = [
        rec("Jacob", "Driving", "arrived", e, u, [50]) for e, u in [(1, 0), (2, 0), (4, 0), (9, 0)]
    ]
    learned = learn(journeys, learn_after=1)
    assert learned.bias == {("Jacob", "Driving"): 3}  # (2 + 4) / 2
    assert learned.dwell == {"Driving": 5}  # under 0 + 2 is below the 5 min floor
