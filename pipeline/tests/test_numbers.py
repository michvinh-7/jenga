import pytest

from topple_pipeline.numbers import check, figures


def texts(s, **kw):
    return [f.text for f in figures(s, **kw)]


@pytest.mark.parametrize("claim, expected", [
    ("AI tutors improve exam scores by 45% compared with lectures.", ["45%"]),
    ("Scores rose 3-fold and dropout fell 12 percent.", ["3-fold", "12 percent"]),
    ("In a trial of 1,200 students, p < 0.05.", ["1,200", "0.05"]),
    ("Anxiety fell by 60% (Harrington et al., 2023, doi:10.99999/llm-invented.2023.481).", ["60%"]),
    ("A 2019 study found lower risk.", []),                     # a year is a date, not a finding
    ("COVID-19 cases fell.", []),                                # part of a name
    ("See https://doi.org/10.1000/abc and PMID: 123456.", []),   # identifiers
    ("Walking for 30 minutes lowers blood pressure.", ["30"]),
    ("A 2.5x speedup, 2.5 times faster.", ["2.5x"]),             # same value counted once
    ("Retention improved.", []),
])
def test_figures_in_claims(claim, expected):
    assert texts(claim) == expected


def test_abstracts_keep_every_number():
    assert texts("Between 2019 and 2021, 45 % of 300 students improved.", claim=False) == ["2019", "2021", "45 %", "300"]


def test_confirmed_when_each_figure_is_in_a_backing_abstract():
    r = check("Exam scores rose by 45% in 300 students.", {
        "a": "Scores improved by 45 percent.", "b": "A trial of 300 students."})
    assert r == {"status": "confirmed", "figures": [{"text": "45%", "found_in": ["a"]}, {"text": "300", "found_in": ["b"]}]}


def test_unconfirmed_when_a_figure_is_missing():
    r = check("Exam scores rose by 45%.", {"a": "Students scored moderately higher than controls (d = 0.3)."})
    assert r["status"] == "unconfirmed" and r["figures"] == [{"text": "45%", "found_in": []}]


def test_percent_matches_a_fraction_and_back():
    assert check("Risk fell by 45%.", {"a": "a 0.45 reduction in risk"})["status"] == "confirmed"
    assert check("A 0.45 reduction.", {"a": "fell by 45%"})["status"] == "confirmed"
    assert check("Risk fell by 45%.", {"a": "risk fell by 4.5%"})["status"] == "unconfirmed"


def test_nothing_to_check_or_nothing_to_check_against():
    assert check("Exercise lowers blood pressure.", {"a": "It does."}) == {"status": "no_figures", "figures": []}
    assert check("It lowers it by 10%.", {}) == {"status": "no_support", "figures": [{"text": "10%", "found_in": []}]}
    assert check("It lowers it by 10%.", {"a": ""})["status"] == "no_support"
