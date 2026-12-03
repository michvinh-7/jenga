"""An abstract giving a different percentage is not proof the source contradicts the claim.

Seen live: "about 20% of health care workers ..." was marked contradicted from an abstract's 11.33%,
while the article's own table gives about 20.9% for the group the claim is about.
"""
from test_grade import MODEL, ans, grade, make, res

from topple_pipeline.grade import grade_edge

ITALY = "In Italy, about 20% of health care workers attending COVID-19 patients were infected."
ITALY_QUOTE = "The cumulative incidence of SARS-CoV-2 infection among the screened HCWs was 11.33% (9.72-13.21)."
ITALY_ABS = "Methods text. " + ITALY_QUOTE + " Working in a COVID-19 ward was associated with infection."


async def test_a_different_percentage_in_an_abstract_is_cant_verify():
    g, _ = await grade([ans("contradicted", ITALY_QUOTE)], abstract=ITALY_ABS, claim=ITALY)
    assert (g.verdict, g.quote, g.source) == ("cant_verify", None, None)
    assert "abstract" in g.reason.lower() and "11.33%" in g.reason and len(g.reason) <= 300


async def test_a_verdict_cached_before_this_rule_is_softened_too_without_a_new_call():
    cc, store, seen, _ = make([ans("contradicted", ITALY_QUOTE)])
    from topple_pipeline.grade import cache_key
    store.cache_put("grade", cache_key(MODEL, ITALY, "10.1/x", ITALY_ABS),
                    {"verdict": "contradicted", "quote": ITALY_QUOTE, "source": "abstract", "reason": "r"})
    g = await grade_edge(cc, store, MODEL, ITALY, res(ITALY_ABS))
    assert g.verdict == "cant_verify" and seen == []


async def test_a_stated_negation_stays_contradicted():
    quote = "Drug X did not reduce mortality (12% versus 12.5%)."
    g, _ = await grade([ans("contradicted", quote)], abstract=quote, claim="Drug X reduced mortality by 30%.")
    assert g.verdict == "contradicted"


async def test_a_claim_without_a_percentage_stays_contradicted():
    quote = "Drug X increased mortality by 12% in adults."
    g, _ = await grade([ans("contradicted", quote)], abstract=quote, claim="Drug X lowers mortality.")
    assert g.verdict == "contradicted"


async def test_a_quote_without_a_percentage_stays_contradicted():
    quote = "Drug X raised mortality in every subgroup studied."
    g, _ = await grade([ans("contradicted", quote)], abstract=quote, claim="Drug X cut mortality by 30%.")
    assert g.verdict == "contradicted"


async def test_when_the_claims_figure_is_in_the_abstract_the_verdict_stands():
    quote = "Mortality rose by 15% with Drug X."
    abstract = quote + " Length of stay fell by 30%."
    g, _ = await grade([ans("contradicted", quote)], abstract=abstract, claim="Drug X cut mortality by 30%.")
    assert g.verdict == "contradicted"


async def test_other_verdicts_are_untouched():
    g, _ = await grade([ans("partly", ITALY_QUOTE)], abstract=ITALY_ABS, claim=ITALY)
    assert g.verdict == "partly"


async def test_topple_live_can_keep_the_models_verdict():
    """Live checks claims for invented statistics, so the caller there opts out."""
    cc, store, _, _ = make([ans("contradicted", ITALY_QUOTE)])
    g = await grade_edge(cc, store, MODEL, ITALY, res(ITALY_ABS), cautious=False)
    assert (g.verdict, g.quote) == ("contradicted", ITALY_QUOTE)
    again = await grade_edge(cc, store, MODEL, ITALY, res(ITALY_ABS))  # the tower, from the same cache
    assert again.verdict == "cant_verify"
