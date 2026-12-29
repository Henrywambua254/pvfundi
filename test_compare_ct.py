import pandas as pd
import pytest
from compare_ct import compare, load_both


def run(clamp, inside=2000.0):
    index = pd.date_range("2025-01-01", periods=4 * 288, freq="5min")
    return compare(pd.Series(clamp, index=index), pd.Series(inside, index=index), 50000)[0]


def test_working():
    assert run(2050.0) == "working"


def test_reversed():
    assert run(-2050.0) == "reversed"


def test_dead():
    assert run(60.0) == "dead"


def test_wrong_size():
    assert run(-1000.0) == "wrong size"


def test_extra_house_loads_are_fine():
    assert run(3500.0) == "working"


def test_exporting_is_not_used():
    assert run(500.0, inside=-2000.0) == "can't tell"


def test_inside_column_is_required():
    with pytest.raises(ValueError, match="inside"):
        load_both("unused.csv", {"phases": {"L1": {"grid": ["A"], "inverter": ["B"]}}})
