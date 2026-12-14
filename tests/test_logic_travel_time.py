"""A travel-time service's reply, read into seconds: plain-Python logic, no Home Assistant."""

import pytest

from custom_components.presence_arrival.logic.travel import parse_travel_time


@pytest.mark.parametrize(
    ("service", "resp", "seconds"),
    [
        ("google", {"status": 200, "content": {"routes": [{"duration": "1234s"}]}}, 1234),
        ("google", {"status": 403, "content": {"error": {"message": "denied"}}}, None),
        ("google", {"status": 200, "content": {}}, None),
        (
            "here",
            {
                "status": 200,
                "content": {
                    "routes": [
                        {
                            "sections": [
                                {"summary": {"duration": 600}},
                                {"summary": {"duration": 90}},
                            ]
                        }
                    ]
                },
            },
            690,
        ),
        ("here", {"status": 401, "content": "Unauthorized"}, None),
        (
            "waze",
            {"routes": [{"name": "A1", "duration": 16.5}, {"name": "B2", "duration": 18}]},
            990,
        ),
        ("waze", {"routes": []}, None),
        ("google", None, None),
        ("google", {"status": 200, "content": {"routes": [{"duration": "90000s"}]}}, None),
    ],
)
def test_parse(service: str, resp: dict | None, seconds: int | None) -> None:
    assert parse_travel_time(service, resp) == seconds
