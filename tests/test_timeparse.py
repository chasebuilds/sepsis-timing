from datetime import datetime

import pytest

from sepsis_timing.timeparse import ParseError, fmt, parse_timestamp


@pytest.mark.parametrize("text,want", [
    ("2026-01-05T09:00", datetime(2026, 1, 5, 9, 0)),
    ("2026-01-05 09:00", datetime(2026, 1, 5, 9, 0)),
    ("2026-01-05T09:00:30", datetime(2026, 1, 5, 9, 0, 30)),
    ("  2026-12-31T23:59  ", datetime(2026, 12, 31, 23, 59)),
    ("2028-02-29T00:00", datetime(2028, 2, 29)),
])
def test_valid(text, want):
    assert parse_timestamp(text) == want


@pytest.mark.parametrize("text", [
    "", "yesterday", "2026-01-05", "09:00", "2026-1-5T09:00", "2026-13-01T09:00",
    "2026-02-30T09:00", "2026-01-05T25:00", "2026-01-05T09:61", "2027-02-29T00:00",
    "2026/01/05 09:00", "2026-01-05T09:00Z", "2026-01-05T09:00+01:00", "not a time",
])
def test_invalid(text):
    with pytest.raises(ParseError):
        parse_timestamp(text)


def test_fmt_round_trip():
    when = datetime(2026, 3, 4, 5, 6)
    assert fmt(when) == "2026-03-04T05:06"
    assert parse_timestamp(fmt(when)) == when


def test_fmt_drops_seconds():
    assert fmt(datetime(2026, 3, 4, 5, 6, 59)) == "2026-03-04T05:06"
