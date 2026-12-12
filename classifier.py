"""Rule-based complaint classifier for CampusFix AI.

This is a keyword-scoring classifier, not a trained machine-learning model and
not an LLM. Every category owns a small dictionary of keywords with weights.
The description is scanned for those keywords and the weights are added up:

    score(category) = sum(weight of each matched keyword)

The highest scoring category wins, but only if the evidence is strong enough
(see MIN_SCORE and MIN_CONFIDENCE below). When it is not, the complaint is
labelled "Other", so an unsure prediction never invents a category.

Because every decision comes from a handful of keywords, it can be explained:
classify() returns the matched keywords and the full score table, and the
success page shows them next to the prediction.

No third-party packages are used, so the whole feature runs on plain Python.
"""

import re
from dataclasses import dataclass
from typing import Dict, Tuple

FALLBACK_CATEGORY = "Other"

# --- tuning knobs ---------------------------------------------------------
# A prediction is only accepted when the winning score is at least MIN_SCORE
# and the winner owns at least MIN_CONFIDENCE of all the evidence found.
MIN_SCORE = 2.0
MIN_CONFIDENCE = 0.55
# A keyword repeated many times should not drown out the rest of the text.
MAX_HITS_PER_KEYWORD = 2
# How many matched keywords to keep for the explanation shown to the student.
MAX_DISPLAY_KEYWORDS = 6

# Allow common inflections so "leak" also matches "leaks", "leaking", "leaked".
_SUFFIX = r"(?:s|es|ed|ing)?"


def _build_pattern(keyword):
    """Compile a whole-word pattern for one keyword (phrases allowed)."""
    words = keyword.split()
    head = r"\s+".join(re.escape(word) for word in words[:-1])
    if head:
        head += r"\s+"
    tail = re.escape(words[-1]) + _SUFFIX
    return re.compile(r"(?<![a-z0-9])" + head + tail + r"(?![a-z0-9])")


# keyword -> weight. Higher weight means the word is a stronger signal.
KEYWORDS = {
    "Classroom / Lab": {
        "classroom": 3, "class room": 3, "lecture hall": 3, "seminar hall": 2,
        "laboratory": 3, "lab": 2, "computer lab": 3, "lab equipment": 2,
        "projector": 3, "smart board": 3, "whiteboard": 2, "blackboard": 2,
        "marker": 1, "podium": 2, "experiment": 2, "practical": 2,
    },
    "Hostel": {
        "hostel": 3, "hostel room": 3, "hostel block": 3, "dorm": 3,
        "dormitory": 3, "warden": 3, "roommate": 2, "room mate": 2,
        "common room": 2, "bunk": 2, "curfew": 2,
    },
    "Wi-Fi / Network": {
        "wifi": 3, "wi-fi": 3, "wi fi": 3, "wireless": 3, "internet": 3,
        "network": 3, "router": 3, "signal": 2, "bandwidth": 3, "ethernet": 3,
        "lan": 3, "access point": 3, "hotspot": 3, "dns": 3, "server": 2,
        "proxy": 2, "vpn": 2, "connection": 1, "disconnect": 2,
    },
    "Electrical": {
        "electrical": 3, "electricity": 3, "electric": 2, "power cut": 3,
        "power outage": 3, "power failure": 3, "power supply": 3,
        "no power": 3, "socket": 3, "switch board": 3, "switchboard": 3,
        "plug point": 3, "plug": 2, "short circuit": 3, "fuse": 3,
        "voltage": 3, "generator": 2, "mcb": 3, "wiring": 3, "wire": 2,
        "shock": 3, "sparking": 3, "spark": 3, "ups": 2, "bulb": 2,
        "tube light": 3, "fan": 2, "light": 1, "overload": 2, "charger": 1,
    },
    "Plumbing / Water": {
        "plumbing": 3, "pipe": 3, "leak": 3, "tap": 3, "faucet": 3,
        "drain": 3, "drainage": 3, "flush": 3, "toilet": 2, "restroom": 2,
        "washroom": 2, "bathroom": 2, "shower": 2, "geyser": 2,
        "water supply": 3, "no water": 3, "water tank": 3, "overflow": 2,
        "sewage": 3, "seepage": 3, "basin": 2, "sink": 2, "clog": 2,
        "water logging": 3, "water cooler": 2, "hot water": 2,
        "drinking water": 2, "water": 1,
    },
    "Cleanliness": {
        "clean": 2, "cleaning": 2, "dirty": 3, "dust": 2, "dusty": 3,
        "garbage": 3, "trash": 3, "rubbish": 3, "litter": 3, "waste": 2,
        "sweep": 2, "mop": 2, "mopped": 3, "mopping": 3, "stain": 2,
        "smell": 2, "stink": 3, "odour": 3, "odor": 3, "unhygienic": 3,
        "hygiene": 2, "cockroach": 3, "insect": 2, "mosquito": 2, "pest": 2,
        "dustbin": 3, "cobweb": 3, "spit": 2, "sanitary": 2,
    },
    "Furniture": {
        "furniture": 3, "chair": 3, "desk": 3, "bench": 3, "table": 2,
        "study table": 3, "cupboard": 2, "almirah": 3, "rack": 2, "stool": 2,
        "drawer": 2, "wobble": 2, "cushion": 2, "broken leg": 2,
    },
    "Canteen": {
        "canteen": 3, "cafeteria": 3, "food": 3, "food quality": 3,
        "stale": 3, "expired": 2, "kitchen": 2, "snacks": 2, "cook": 2,
        "chef": 2, "plate": 2, "canteen staff": 3, "menu": 2, "meal": 2,
        "breakfast": 2, "lunch": 2, "dinner": 2, "mess": 2, "price": 1,
    },
    "Library": {
        "library": 3, "librarian": 3, "book": 3, "journal": 2, "catalogue": 2,
        "catalog": 2, "borrow": 2, "reading room": 3, "shelf": 2,
        "newspaper": 2, "e-resource": 2, "membership": 2, "due date": 2,
    },
    "Security": {
        "security": 3, "guard": 3, "watchman": 3, "cctv": 3, "camera": 2,
        "theft": 3, "stolen": 3, "steal": 3, "thief": 3, "intruder": 3,
        "stranger": 3, "harassment": 3, "unsafe": 3, "safety": 2,
        "gate pass": 3, "id card": 2, "identity card": 2, "parking": 2,
        "rash driving": 3, "fight": 2, "smoking": 2, "alcohol": 2,
        "lock": 2, "patrol": 2, "unauthorized entry": 3,
        "unauthorised entry": 3,
    },
}

# category -> tuple of (keyword, weight, compiled pattern)
_LEXICON = {
    category: tuple(
        (keyword, weight, _build_pattern(keyword))
        for keyword, weight in keywords.items()
    )
    for category, keywords in KEYWORDS.items()
}


@dataclass(frozen=True)
class Classification:
    """The outcome of one classification, including why it was chosen."""

    category: str
    confidence: float
    keywords: Tuple[str, ...]
    scores: Dict[str, float]

    @property
    def is_confident(self):
        return self.category != FALLBACK_CATEGORY

    @property
    def explanation(self):
        if not self.scores:
            return "No category keywords were found in the description."
        if not self.keywords:
            return "The description did not contain a clear category signal."
        matched = ", ".join(self.keywords)
        if self.category == FALLBACK_CATEGORY:
            return f"Evidence was split between categories ({matched})."
        return f"Matched keywords: {matched}."


def _display_keywords(matched, scores):
    """Pick the strongest matched keywords across categories for display."""
    ordered = sorted(matched.items(), key=lambda item: (-scores[item[0]], item[0]))
    picked = []
    for _, hits in ordered:
        for keyword in hits:
            if keyword not in picked:
                picked.append(keyword)
    return tuple(picked[:MAX_DISPLAY_KEYWORDS])


def _score_category(text, entries):
    """Return (score, matched keywords) for one category.

    Keywords are tried longest first and a match overlapping one that was
    already counted is skipped, so a phrase and a word inside it cannot score
    twice for the same characters: "computer lab" is worth 3, not 3 + 2 for
    the "lab" it already covers.
    """
    found = []
    for keyword, weight, pattern in entries:
        for match in pattern.finditer(text):
            found.append((match.end() - match.start(), match.start(), keyword, weight))
    # Longest span first; equal spans stay in left-to-right order.
    found.sort(key=lambda item: (-item[0], item[1], item[2]))

    score = 0.0
    hits = []
    counts = {}
    taken = []
    for length, start, keyword, weight in found:
        end = start + length
        if any(start < taken_end and taken_start < end
               for taken_start, taken_end in taken):
            continue
        taken.append((start, end))
        if counts.get(keyword, 0) >= MAX_HITS_PER_KEYWORD:
            continue
        counts[keyword] = counts.get(keyword, 0) + 1
        score += weight
        hits.append(keyword)
    return score, hits


def score_description(description):
    """Return {category: score} for every category that matched at least once."""
    text = (description or "").lower()
    scores = {}
    for category, entries in _LEXICON.items():
        score, _hits = _score_category(text, entries)
        if score:
            scores[category] = score
    return scores


def classify(description):
    """Classify a complaint description and return a Classification.

    Falls back to "Other" when nothing matched, when the top score is too low,
    when two categories tie, or when the winner is too weak compared to the
    rest of the evidence.
    """
    text = (description or "").lower()
    scores = {}
    matched = {}
    for category, entries in _LEXICON.items():
        score, hits = _score_category(text, entries)
        if score:
            scores[category] = score
            matched[category] = hits

    if not scores:
        return Classification(FALLBACK_CATEGORY, 0.0, (), {})

    ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    best_category, best_score = ranked[0]
    total = sum(scores.values())
    confidence = round(best_score / total, 2)

    # A tie means two categories are equally likely: say Other rather than guess.
    if len(ranked) > 1 and ranked[1][1] == best_score:
        return Classification(
            FALLBACK_CATEGORY, confidence, _display_keywords(matched, scores), scores
        )

    if best_score < MIN_SCORE or confidence < MIN_CONFIDENCE:
        return Classification(
            FALLBACK_CATEGORY, confidence, _display_keywords(matched, scores), scores
        )

    return Classification(
        best_category, confidence, tuple(matched[best_category]), scores
    )
