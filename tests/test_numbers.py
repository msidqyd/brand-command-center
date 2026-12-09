import pytest

from scraper.numbers import parse_count, parse_percent, parse_price, parse_rating


@pytest.mark.parametrize("text, expected", [
    ("10 rb+", 10_000), ("96,9rb", 96_900), ("96.9rb", 96_900), ("2.647", 2_647), ("2,647", 2_647),
    ("70+", 70), ("100rb+ terjual", 100_000), ("Terjual 500 rb+", 500_000), ("1,2jt", 1_200_000),
    ("(45rb rating)", 45_000), ("(835 rating)", 835), ("11,6 rb", 11_600), ("3.088", 3_088),
    ("1 jt+", 1_000_000), ("", None), (None, None), ("tidak ada", None),
])
def test_parse_count(text, expected):
    assert parse_count(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("Rp83.000", 83_000), ("Rp 1.250.000", 1_250_000), ("Rp90.312", 90_312), ("", None), (None, None),
])
def test_parse_price(text, expected):
    assert parse_price(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("4.9", 4.9), ("4,9", 4.9), ("bintang 5", 5.0), ("5.0 / 5.0", 5.0), ("", None), ("abc", None),
])
def test_parse_rating(text, expected):
    assert parse_rating(text) == expected


def test_parse_percent():
    assert parse_percent("52%") == 52
    assert parse_percent("diskon") is None
