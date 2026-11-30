import pytest

from app import dialogue, parser


@pytest.mark.parametrize("text,current,decision,state", [
    ("yes", "none", "confirm", "none"),
    ("Yes, that's right", "low", "confirm", "low"),
    ("haan", "none", "confirm", "none"),
    ("हाँ, सही है", "low", "confirm", "low"),
    ("అవును", "none", "confirm", "none"),
    ("avunu", "low", "confirm", "low"),
    ("no", "none", "reject", None),
    ("नहीं", "low", "reject", None),
    ("లేదు", "none", "reject", None),
    ("kaadu", "none", "reject", None),
    ("No, it is low pressure", "none", "correct", "low"),
    ("नहीं, पानी कम आ रहा है", "none", "correct", "low"),
    ("లేదు, నీళ్లు తక్కువగా వస్తున్నాయి", "none", "correct", "low"),
    ("nahi, pressure kam hai", "none", "correct", "low"),
    ("no, water is fine", "low", "correct", "normal"),
    ("water is very weak", "none", "correct", "low"),
    ("I don't know", "none", "unknown", None),
    ("पता नहीं", "low", "unknown", None),
    ("తెలియదు", "low", "unknown", None),
    ("banana", "low", "unclear", None),
])
def test_confirmation_replies(text, current, decision, state):
    r = dialogue.interpret_confirmation(text, current)
    assert r["decision"] == decision, (text, r)
    assert r["state"] == state, (text, r)


@pytest.mark.parametrize("text,ans", [
    ("yes", "yes"), ("haan", "yes"), ("हाँ", "yes"), ("అవును", "yes"), ("ఉంటుంది", "yes"),
    ("yes it usually comes now", "yes"),
    ("no", "no"), ("nahi", "no"), ("नहीं", "no"), ("లేదు", "no"), ("no, supply is off today", "no"),
    ("not sure", "unsure"), ("I don't know", "unsure"), ("पता नहीं", "unsure"), ("తెలియదు", "unsure"),
    ("pata nahi", "unsure"), ("hmm", None),
])
def test_supply_replies(text, ans):
    assert dialogue.interpret_supply(text) == ans


@pytest.mark.parametrize("text,state", [
    ("No problem, water is fine", "normal"),
    ("Pressure is not low", "normal"),
    ("कोई दिक्कत नहीं, पानी ठीक है", "normal"),
    ("koi dikkat nahi", "normal"),
    ("ఏ సమస్య లేదు", "normal"),
    ("water is not coming", "none"),
    ("no water at all", "none"),
])
def test_negation(text, state):
    assert parser.parse(text)["state"] == state


def test_muddy_only_has_no_flow_state():
    r = parser.parse("The water is muddy and smells")
    assert r["state"] is None and r["muddy"] is True


@pytest.mark.parametrize("lang", ["en", "hi", "te"])
@pytest.mark.parametrize("state", ["none", "low", "normal"])
def test_readback_and_supply_prompts_exist(lang, state):
    assert dialogue.readback(lang, state, False)
    assert dialogue.readback(lang, None, True)
    assert dialogue.SUPPLY_QUESTION[lang]


@pytest.mark.parametrize("text,state", [
    # a bare leading "no" answers the question; the rest of the sentence says how the water is
    ("No, water is fine", "normal"), ("No, it's coming normally", "normal"), ("nahi, theek hai", "normal"),
    ("లేదు, నీళ్లు బాగానే వస్తున్నాయి", "normal"), ("No, it is very weak", "low"),
    ("no no, nothing is coming", "none"), ("no", "none"), ("नहीं", "none"), ("లేదు", "none"), ("nahi", "none"),
    # "I don't know (since when)" must not swallow the actual report
    ("maybe since morning, but no water at all", "none"),
    ("I don't know when it started, but the tap is dry", "none"),
    ("पता नहीं कब से, पर पानी बिल्कुल नहीं आ रहा", "none"),
    ("no idea why, water is very weak", "low"),
    ("I don't know", None), ("पता नहीं", None), ("తెలియదు", None),
])
def test_leading_no_and_dont_know_in_reports(text, state):
    assert parser.parse(text)["state"] == state
