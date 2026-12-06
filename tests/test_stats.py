import pytest

from sepsis_timing.stats import median, pct, percentile, summary


@pytest.mark.parametrize("vals,p,want", [
    ([5], 0, 5), ([5], 50, 5), ([5], 100, 5), ([1, 2], 50, 1.5), ([1, 2, 3], 50, 2),
    ([1, 2, 3, 4], 50, 2.5), ([1, 2, 3, 4, 5], 90, 4.6), ([10, 20, 30, 40], 0, 10),
    ([10, 20, 30, 40], 100, 40), ([4, 1, 3, 2], 25, 1.75), ([0, 100], 90, 90),
    (list(range(1, 11)), 90, 9.1), (list(range(101)), 90, 90), ([3, 3, 3], 75, 3),
])
def test_percentile_type7(vals, p, want):
    assert percentile(vals, p) == pytest.approx(want)


@pytest.mark.parametrize("p", [-1, 100.1, 101])
def test_percentile_range(p):
    with pytest.raises(ValueError):
        percentile([1, 2], p)


def test_percentile_empty():
    with pytest.raises(ValueError):
        percentile([], 50)


def test_median_matches():
    assert median([9, 1, 5]) == 5


def test_summary_empty_and_rounded():
    assert summary([]) == {"median": 0.0, "p90": 0.0, "p95": 0.0}
    assert summary([1, 2, 4])["median"] == 2.0


@pytest.mark.parametrize("a,b,want", [(1, 3, 33.3), (0, 5, 0.0), (5, 5, 100.0), (3, 0, 0.0),
                                       (2, 3, 66.7)])
def test_pct(a, b, want):
    assert pct(a, b) == want
