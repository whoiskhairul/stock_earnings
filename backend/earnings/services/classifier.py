from dataclasses import dataclass
import re


EARNINGS_TERMS = [
    "earnings",
    "financial results",
    "quarter results",
    "quarterly results",
    "results for",
    "reports results",
    "announces results",
    "fiscal",
]

EXCLUSION_TERMS = [
    "conference",
    "webcast",
    "dividend",
    "presentation",
    "shareholder meeting",
    "appoints",
]


@dataclass(frozen=True)
class Classification:
    is_earnings_release: bool
    score: int
    reason: str


def normalize_for_match(value):
    return re.sub(r"\s+", " ", (value or "").lower()).strip()


def classify_release(title="", url="", text="", company=None):
    haystack = normalize_for_match(" ".join([title or "", url or "", (text or "")[:2000]]))
    score = 0
    reasons = []

    for term in EARNINGS_TERMS:
        if term in haystack:
            score += 2
            reasons.append(term)

    if re.search(r"\bq[1-4]\b|\bfirst quarter\b|\bsecond quarter\b|\bthird quarter\b|\bfourth quarter\b", haystack):
        score += 1
        reasons.append("quarter")

    if "non-gaap" in haystack or "gaap" in haystack:
        score += 1
        reasons.append("gaap")

    if company:
        name = normalize_for_match(getattr(company, "name", ""))
        ticker = normalize_for_match(getattr(company, "ticker", ""))
        if name and name in haystack:
            score += 1
            reasons.append("company")
        if ticker and re.search(rf"\b{re.escape(ticker)}\b", haystack):
            score += 1
            reasons.append("ticker")

    for term in EXCLUSION_TERMS:
        if term in haystack and score < 4:
            score -= 2
            reasons.append(f"excluded:{term}")

    return Classification(
        is_earnings_release=score >= 3,
        score=score,
        reason=", ".join(reasons) if reasons else "no strong earnings terms",
    )
