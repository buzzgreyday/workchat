"""
The one way configuration numbers are read, whatever shape they arrive in.
"""
import pytest

from app.common.parsing import parse_float, parse_int


@pytest.mark.parametrize("value", [5, "5", " 5 ", "5\n"])
def test_a_whole_number_in_any_shape(value):
    assert parse_int("n", value, minimum=0) == 5


@pytest.mark.parametrize("value", [-1, "-1", "five", "1.5", True, None, 2.0])
def test_a_whole_number_below_the_minimum_or_not_one_is_refused(value):
    with pytest.raises(ValueError, match="'n'"):
        parse_int("n", value, minimum=0)


def test_the_minimum_is_the_caller_s():
    assert parse_int("n", 0, minimum=0) == 0
    with pytest.raises(ValueError):
        parse_int("n", 0, minimum=1)


@pytest.mark.parametrize("value", [2.5, "2.5", " 2.5 ", 3])
def test_a_number_in_any_shape(value):
    assert parse_float("t", value, above=0) == float(str(value).strip())


@pytest.mark.parametrize("value", [0, "0", -1, "soon", True, None, float("nan"), "nan", float("inf"), "Infinity"])
def test_a_number_not_above_the_floor_or_not_finite_is_refused(value):
    with pytest.raises(ValueError, match="'t'"):
        parse_float("t", value, above=0)
