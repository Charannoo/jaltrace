"""
Keyless trilingual understanding of resident speech (English, Hindi, Telugu,
plus romanised Hinglish / Tenglish).

Turns an utterance such as
    "నీళ్లు వస్తున్నాయి కానీ చాలా తక్కువగా"
    "subah se paani bilkul nahi aa raha, aur ganda bhi hai"
    "water is coming but very weak"
into a structured observation: {state: none|low|normal, muddy: bool, since: str|None}.

Order matters: "no water" patterns are checked before "low", and "low" before
"normal", because natural sentences mix them ("water is coming but weak").
"""
from __future__ import annotations

import re
import unicodedata

NONE_PATTERNS = [
    # English
    r"\bno water\b", r"\bnot coming\b", r"\bisn'?t coming\b", r"\bnot (?:getting|receiving)\b",
    r"\bno supply\b", r"\b(?:tap|taps) (?:is |are )?dry\b", r"\bdry tap", r"\bnothing (?:is )?coming\b",
    r"\bnot at all\b", r"\bzero water\b", r"\bcompletely stopped\b",
    r"\bwater (?:has )?stopped\b", r"\bnot a drop\b",
    # Hindi (Devanagari)
    r"पानी नहीं", r"नहीं आ रहा", r"नहीं आया", r"बिल्कुल नहीं", r"बिलकुल नहीं", r"बंद है",
    # Hinglish
    r"\bpaani nahi\b", r"\bpani nahi\b", r"\bnahi aa raha\b", r"\bnahin aa raha\b", r"\bbilkul nahi\b",
    r"\bnahi aaya\b", r"\bband hai\b",
    # Telugu
    r"రావడం లేదు", r"రావట్లేదు", r"రాలేదు", r"అసలు రావ", r"నీళ్లు లేవు", r"నీరు లేదు",
    r"ఆగిపోయ",
    # Tenglish
    r"\braavatledu\b", r"\bravatledu\b", r"\braledu\b", r"\bneellu levu\b",
]

LOW_PATTERNS = [
    r"\blow pressure\b", r"\bpressure is low\b", r"\bvery low\b", r"\bweak\b", r"\bslow(?:ly)?\b",
    r"\btrickl", r"\bdrip", r"\bvery (?:little|less)\b", r"\bthin stream\b", r"\bless water\b",
    r"\bnot enough\b", r"\bbarely\b", r"\blow\b",
    r"कम", r"धीरे", r"प्रेशर कम", r"पतली धार", r"थोड़ा", r"बूंद",
    r"\bkam\b", r"\bdheere\b", r"\bdhire\b", r"\bpressure kam\b", r"\bthoda\b",
    r"తక్కువ", r"నెమ్మది", r"సన్నగా", r"కొంచెం", r"ప్రెషర్ లేదు",
    r"\btakkuva\b", r"\bnemmadi", r"\bkonchem\b",
]

NORMAL_PATTERNS = [
    r"\bnormal(?:ly)?\b", r"\bfine\b", r"\bgood\b", r"\bokay\b", r"\bok\b", r"^\s*yes\b", r"\bcoming\b",
    r"\bfull (?:pressure|flow)\b", r"\bproperly\b",
    r"ठीक", r"हाँ", r"हां", r"आ रहा", r"सही",
    r"\btheek\b", r"\bthik\b", r"^\s*haan?\b", r"\baa raha\b", r"\bsahi\b",
    r"బాగానే", r"బాగా", r"వస్తున్నాయి", r"వస్తోంది", r"అవును", r"సరిగ్గా",
    r"\bbaagane\b", r"\bbagane\b", r"\bvastunnayi\b", r"\bavunu\b",
]

MUDDY_PATTERNS = [
    r"\bmudd", r"\bdirty\b", r"\bbrown\b", r"\byellow", r"\bsmell", r"\bstink", r"\bcontaminat",
    r"\bturbid\b", r"\bsewage\b", r"\bblack water\b",
    r"गंदा", r"गन्दा", r"मटमैला", r"बदबू", r"मिट्टी", r"\bganda\b", r"\bmatmaila\b", r"\bbadbu\b",
    r"మురికి", r"బురద", r"వాసన", r"మట్టి", r"\bmuriki\b", r"\bburada\b", r"\bvaasana\b",
]

SINCE_PATTERNS = [
    (r"since (\d{1,2})\s*(am|pm|o'?clock)?", lambda m: f"since {m.group(1)} {m.group(2) or ''}".strip()),
    (r"since (?:the )?morning|subah se|सुबह से|ఉదయం నుండి|ఉదయం నుంచి|podduna nunchi", lambda m: "since morning"),
    (r"since yesterday|kal se|कल से|నిన్న(?:టి)? నుండి|నిన్నటి నుంచి|ninna nunchi", lambda m: "since yesterday"),
    (r"since (?:last )?night|raat se|रात से|రాత్రి నుండి|రాత్రి నుంచి", lambda m: "since last night"),
    (r"(\d+)\s*(?:days?|din|दिन|రోజులు|రోజుల)", lambda m: f"for {m.group(1)} days"),
]

# A bare leading "no" / "नहीं" / "లేదు" answers the question ("is water coming?").
# It only means "no water" when nothing else in the sentence says how the water is:
# "No, it's very weak" is low pressure, "nahi, theek hai" is normal.
LEADING_NO = [r"^\s*no\b", r"\bno,? no\b", r"^\s*नहीं", r"^\s*nahi\b", r"^\s*nahin\b", r"^\s*లేదు", r"^\s*ledu\b"]

# "I don't know (when it started)" is not a report by itself, and "पता नहीं" must not be
# read as "नहीं" (no). These phrases are removed before scanning for the flow state.
DONT_KNOW = [
    r"\bi? ?(?:do ?n'?t|dont|do not) know\b", r"\bnot sure\b", r"\bno idea\b", r"\bcan'?t say\b",
    r"\bunsure\b", r"\bmaybe\b", r"\bnot certain\b",
    r"पता नहीं", r"मालूम नहीं", r"पता नही", r"शायद", r"कह नहीं सकत",
    r"\bpata nahi?n?\b", r"\bmaloom nahi\b", r"\bmalum nahi\b", r"\bshayad\b",
    r"తెలియదు", r"తెలీదు", r"చెప్పలేను", r"ఏమో", r"\bteliyadu\b", r"\btheliyadu\b", r"\btelidu\b", r"\bemo\b",
]

# Negated complaints mean "water is fine". These are removed from the text
# before the none/low scan, so "no problem" is not read as "no (water)" and
# "pressure is not low" is not read as "low".
NEGATED_COMPLAINT = [
    r"\bno (?:problem|issue|complaint|trouble)s?\b", r"\bnothing wrong\b",
    r"\b(?:pressure )?(?:is )?not (?:low|weak|bad|slow)\b", r"\bnot a problem\b",
    r"कोई (?:दिक्कत|समस्या|परेशानी|प्रॉब्लम) नहीं", r"(?:दिक्कत|समस्या|परेशानी) नहीं",
    r"\b(?:koi )?(?:dikkat|problem|samasya|pareshani) nahi?n?\b",
    r"(?:ఏ )?సమస్య(?:ా)? లేదు", r"ఇబ్బంది లేదు", r"\b(?:samasya|problem|ibbandi) ledu\b",
]

_compiled = {
    name: [re.compile(p, re.IGNORECASE) for p in pats]
    for name, pats in {
        "none": NONE_PATTERNS, "low": LOW_PATTERNS,
        "normal": NORMAL_PATTERNS, "muddy": MUDDY_PATTERNS, "negated": NEGATED_COMPLAINT,
        "leading_no": LEADING_NO, "dont_know": DONT_KNOW,
    }.items()
}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = text.replace("’", "'").replace("।", ".")
    return re.sub(r"\s+", " ", text).strip()


def _hits(kind: str, text: str) -> list[str]:
    return [m.group(0) for p in _compiled[kind] if (m := p.search(text))]


def detect_language(text: str) -> str:
    if re.search(r"[ఀ-౿]", text):
        return "te"
    if re.search(r"[ऀ-ॿ]", text):
        return "hi"
    return "en"


def parse(text: str) -> dict:
    t = normalise(text)
    scan = t
    for p in _compiled["dont_know"]:
        scan = p.sub(" ", scan)
    negated = _hits("negated", scan)
    for p in _compiled["negated"]:
        scan = p.sub(" ", scan)
    scan = re.sub(r"^[\s,.!?]+", "", scan)
    none_h, low_h, norm_h = _hits("none", scan), _hits("low", scan), _hits("normal", scan) + negated
    lead_h = _hits("leading_no", scan)
    muddy_h = _hits("muddy", t)

    if none_h:
        state, matched = "none", none_h
    elif lead_h and not (low_h or norm_h):
        state, matched = "none", lead_h
    elif low_h:
        state, matched = "low", low_h
    elif norm_h:
        state, matched = "normal", norm_h
    else:
        # No flow cue. "The water is muddy" says nothing about pressure, so the
        # flow state stays unknown; muddy water is kept as a quality flag only.
        state, matched = None, []

    since = None
    for pat, fmt in SINCE_PATTERNS:
        m = re.search(pat, t, re.IGNORECASE)
        if m:
            since = fmt(m)
            break

    confidence = 0.0 if state is None else min(0.95, 0.6 + 0.15 * len(matched))
    return {
        "state": state,
        "muddy": bool(muddy_h),
        "since": since,
        "language": detect_language(t),
        "confidence": round(confidence, 2),
        "matched": matched + muddy_h,
        "engine": "rules",
        "text": t,
    }
