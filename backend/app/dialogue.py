"""
Spoken confirmation dialogue (keyless, English / Hindi / Telugu + romanised).

After a resident's free-form report is parsed, JalTrace reads its
interpretation back, asks the resident to confirm or correct it, and (for
"no water" / "low pressure" reports) asks whether water is normally supplied
at this time. These helpers build the spoken prompts and interpret the short
replies: yes / no / not sure / "I don't know", plus corrections such as
"no, it is low pressure".
"""
from __future__ import annotations

import re

from . import parser

STATE_TEXT = {
    "en": {"none": "no water is coming", "low": "water is coming with low pressure",
           "normal": "water is coming normally"},
    "hi": {"none": "पानी बिल्कुल नहीं आ रहा", "low": "पानी कम दबाव से आ रहा है",
           "normal": "पानी ठीक आ रहा है"},
    "te": {"none": "నీళ్లు అసలు రావడం లేదు", "low": "నీళ్లు తక్కువ ప్రెషర్‌తో వస్తున్నాయి",
           "normal": "నీళ్లు బాగానే వస్తున్నాయి"},
}
MUDDY_TEXT = {"en": ", and the water looks dirty", "hi": ", और पानी गंदा है", "te": ", మరియు నీళ్లు మురికిగా ఉన్నాయి"}
READBACK = {
    "en": "I understood: {what}. Is that correct? Please say yes or no.",
    "hi": "मैंने समझा: {what}। क्या यह सही है? हाँ या नहीं बोलिए।",
    "te": "నాకు అర్థమైంది: {what}. ఇది సరైనదేనా? అవును లేదా కాదు అని చెప్పండి.",
}
QUALITY_ONLY = {
    "en": "I understood that the water looks dirty, but not whether it is flowing. Is water coming normally, weakly, or not at all?",
    "hi": "मैंने समझा कि पानी गंदा है, पर यह नहीं कि पानी आ रहा है या नहीं। पानी ठीक, कम, या बिल्कुल नहीं आ रहा?",
    "te": "నీళ్లు మురికిగా ఉన్నాయని అర్థమైంది, కానీ నీళ్లు వస్తున్నాయో లేదో తెలియలేదు. బాగానే, తక్కువగా, లేక అసలు రావడం లేదా?",
}
SUPPLY_QUESTION = {
    "en": "Is water normally supplied at this time of day? Please say yes, no, or not sure.",
    "hi": "क्या इस समय आम तौर पर पानी की सप्लाई होती है? हाँ, नहीं, या पता नहीं बोलिए।",
    "te": "ఈ సమయంలో సాధారణంగా నీళ్ల సరఫరా ఉంటుందా? అవును, లేదు, లేదా తెలియదు అని చెప్పండి.",
}
THANKS = {
    "en": "Thank you. Your report has been recorded.",
    "hi": "धन्यवाद। आपकी जानकारी दर्ज कर ली गई है।",
    "te": "ధన్యవాదాలు. మీ సమాచారం నమోదు చేయబడింది.",
}

# "I don't know" must be checked before yes/no: "पता नहीं" contains "नहीं".
DONT_KNOW = [
    r"\bi? ?(?:do ?n'?t|dont|do not) know\b", r"\bnot sure\b", r"\bno idea\b", r"\bcan'?t say\b",
    r"\bunsure\b", r"\bmaybe\b", r"\bnot certain\b",
    r"पता नहीं", r"मालूम नहीं", r"पता नही", r"शायद", r"कह नहीं सकत",
    r"\bpata nahi?n?\b", r"\bmaloom nahi\b", r"\bmalum nahi\b", r"\bshayad\b",
    r"తెలియదు", r"తెలీదు", r"చెప్పలేను", r"ఏమో", r"\bteliyadu\b", r"\btheliyadu\b", r"\btelidu\b", r"\bemo\b",
]
# Indic scripts have combining vowel signs, so no \b after them.
YES = [
    r"^(?:yes|yeah|yep|yup|ya|correct|right|that'?s right|sure|ok|okay|true)\b",
    r"^(?:haan?|ha|ji haan|jee haan|ji|sahi|theek hai|thik hai)\b",
    r"^(?:हाँ|हां|हा(?=[\s,.!?]|$)|जी|सही|ठीक है|होती है)",
    r"^(?:అవును|ఔను|సరే|సరైనదే|సరి|ఉంటుంది|అది సరే)",
    r"^(?:avunu|aunu|sare|untundi)\b",
]
NO = [
    r"^(?:no|nope|nah|wrong|incorrect|not correct|not right|that'?s wrong)\b",
    r"^(?:nahi|nahin|nai|galat|na)\b",
    r"^(?:नहीं|नही|ना(?=[\s,.!?]|$)|गलत|ग़लत)",
    r"^(?:లేదు|కాదు|తప్పు|ఉండదు)",
    r"^(?:ledu|kaadu|kadu|thappu|tappu|undadu)\b",
]
_c = {k: [re.compile(p, re.IGNORECASE) for p in v] for k, v in
      {"dk": DONT_KNOW, "yes": YES, "no": NO}.items()}


def _clean(text: str) -> str:
    t = parser.normalise(text).lower()
    return re.sub(r"^[\s,.!?\-]+", "", t)


def is_dont_know(text: str) -> bool:
    t = _clean(text)
    return any(p.search(t) for p in _c["dk"])


def yes_no(text: str) -> tuple[str | None, str]:
    """Return ("yes"|"no"|None, remainder after the leading yes/no word)."""
    t = _clean(text)
    for kind in ("no", "yes"):  # "no" first so "nahi" is not read as "na"+"hi"
        for p in _c[kind]:
            m = p.match(t)
            if m:
                return kind, t[m.end():].strip(" ,.!?-")
    return None, t


def readback(lang: str, state: str | None, muddy: bool) -> str:
    lang = lang if lang in READBACK else "en"
    if state is None:
        return QUALITY_ONLY[lang]
    what = STATE_TEXT[lang][state] + (MUDDY_TEXT[lang] if muddy else "")
    return READBACK[lang].format(what=what)


def interpret_confirmation(text: str, current_state: str | None) -> dict:
    """Resident's reply to the read-back.

    Returns {"decision": "confirm"|"correct"|"reject"|"unknown"|"unclear", "state": ...}.
      "yes"                         -> confirm
      "no, it is low pressure"      -> correct to low
      "no"                          -> reject (ask the resident to repeat)
      "water is weak" (no yes/no)   -> correct to the newly stated state
      "I don't know"                -> unknown (nothing enters inference)
    """
    if is_dont_know(text):
        return {"decision": "unknown", "state": None}
    yn, rest = yes_no(text)
    restated = parser.parse(rest)["state"] if rest else None
    if yn == "yes":
        if current_state is None and restated:
            return {"decision": "correct", "state": restated}
        return {"decision": "confirm", "state": current_state}
    if yn == "no":
        if restated and restated != current_state:
            return {"decision": "correct", "state": restated}
        return {"decision": "reject", "state": None}
    if restated:
        if restated == current_state:
            return {"decision": "confirm", "state": current_state}
        return {"decision": "correct", "state": restated}
    return {"decision": "unclear", "state": None}


def interpret_supply(text: str) -> str | None:
    """Reply to 'is water normally supplied now?' -> 'yes' | 'no' | 'unsure' | None."""
    if is_dont_know(text):
        return "unsure"
    t = _clean(text)
    if re.search(r"not (?:the )?(?:supply|usual|normal) time|no supply (?:now|today|at this time)|supply (?:is )?off|"
                 r"comes only|only in the (?:morning|evening)|alternate day|not today", t):
        return "no"
    yn, _ = yes_no(t)
    if yn:
        return yn
    if re.search(r"supply time|usually comes|normally comes|should (?:be )?com|every day at this time|"
                 r"is supply time|आम तौर पर आता|इसी समय आता|ఈ సమయంలో వస్తాయి|రోజూ వస్తాయి", t):
        return "yes"
    return None
