import pytest

from app import parser
from app.inference import SIM_ANSWERS

CASES = [
    # English
    ("No water since 6 am", "none", False),
    ("Water is coming but very weak", "low", False),
    ("The water is muddy and smells", None, True),
    ("Water is fine here", "normal", False),
    ("tap is dry since yesterday", "none", False),
    # Hindi
    ("सुबह से पानी बिल्कुल नहीं आ रहा", "none", False),
    ("पानी बहुत कम आ रहा है", "low", False),
    ("पानी ठीक आ रहा है", "normal", False),
    ("पानी गंदा और मटमैला आ रहा है", "normal", True),
    # Hinglish
    ("subah se paani nahi aa raha", "none", False),
    ("pressure kam hai", "low", False),
    ("haan theek hai", "normal", False),
    # Telugu
    ("ఉదయం నుండి నీళ్లు రావడం లేదు", "none", False),
    ("నీళ్లు చాలా తక్కువగా వస్తున్నాయి", "low", False),
    ("నీళ్లు బాగానే వస్తున్నాయి", "normal", False),
    ("నీళ్లు బురదగా, మురికిగా వస్తున్నాయి", "normal", True),
    # Tenglish
    ("neellu raavatledu", "none", False),
    ("takkuva vastunnayi", "low", False),
]


@pytest.mark.parametrize("text,state,muddy", CASES)
def test_phrases(text, state, muddy):
    r = parser.parse(text)
    if state is not None:
        assert r["state"] == state, r
    assert r["muddy"] == muddy, r


@pytest.mark.parametrize("state", ["none", "low", "normal"])
@pytest.mark.parametrize("lang", ["en", "hi", "te"])
def test_simulated_answers_round_trip(state, lang):
    assert parser.parse(SIM_ANSWERS[state][lang])["state"] == state


def test_since_and_language():
    r = parser.parse("నిన్నటి నుంచి నీళ్లు రావడం లేదు")
    assert r["language"] == "te" and r["since"] == "since yesterday"
    assert parser.parse("No water since 6 am")["since"] == "since 6 am"


def test_unclear_speech_is_rejected():
    assert parser.parse("hello how are you")["state"] is None
