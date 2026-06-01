from dataclasses import dataclass, field
from decimal import Decimal
import json
import os
import re

from openai import OpenAI
from pydantic import BaseModel, Field, ValidationError, field_validator

from .normalization import normalize_revenue_to_millions, parse_decimal


MONEY_RE = re.compile(
    r"(?P<value>\(?-?\$?\s*\d[\d,]*(?:\.\d+)?\)?)\s*(?P<unit>billion|billions|million|millions|thousand|bn|m|b)?",
    re.IGNORECASE,
)

EPS_RE = re.compile(r"\$?\s*(?P<value>\(?-?\d+\.\d+\)?)")


class AIExtractionPayload(BaseModel):
    actual_revenue_millions: Decimal | None = None
    actual_non_gaap_diluted_eps: Decimal | None = None
    guidance_text: str = ""
    custom_metrics: dict[str, str] = Field(default_factory=dict)
    confidence: float = 0.0
    notes: str = ""

    @field_validator("confidence")
    @classmethod
    def clamp_confidence(cls, value):
        return max(0.0, min(float(value or 0), 1.0))


@dataclass
class ExtractionPayload:
    actual_revenue_millions: Decimal | None = None
    actual_non_gaap_diluted_eps: Decimal | None = None
    guidance_text: str = ""
    custom_metrics: dict[str, str] = field(default_factory=dict)
    ai_used: bool = False
    confidence: float = 0.0
    notes: str = ""

    @property
    def has_core_numbers(self):
        return self.actual_revenue_millions is not None and self.actual_non_gaap_diluted_eps is not None


def deterministic_extract(text, custom_metric_keywords=""):
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    revenue = extract_revenue(lines)
    eps = extract_non_gaap_eps(lines)
    guidance = extract_guidance(text)
    custom_metrics = extract_custom_metrics(lines, custom_metric_keywords)

    confidence = 0.35
    if revenue is not None:
        confidence += 0.2
    if eps is not None:
        confidence += 0.25
    if guidance:
        confidence += 0.05

    return ExtractionPayload(
        actual_revenue_millions=revenue,
        actual_non_gaap_diluted_eps=eps,
        guidance_text=guidance,
        custom_metrics=custom_metrics,
        ai_used=False,
        confidence=min(confidence, 0.85),
        notes="deterministic extraction",
    )


def extract_revenue(lines):
    best = None
    best_score = -1
    for line in lines[:500]:
        lower = line.lower()
        if not any(term in lower for term in ["revenue", "revenues", "net sales", "sales were"]):
            continue
        if any(term in lower for term in ["outlook", "guidance", "expects", "expected", "forecast"]):
            continue
        for match in MONEY_RE.finditer(line):
            unit = (match.group("unit") or "million").lower()
            value = normalize_revenue_to_millions(match.group("value"), unit)
            if value is None:
                continue
            score = 1
            if "total revenue" in lower or "total revenues" in lower:
                score += 3
            if "revenue was" in lower or "revenues were" in lower or "revenue of" in lower:
                score += 2
            if "net sales" in lower:
                score += 1
            if "increase" in lower or "decrease" in lower or "%" in lower:
                score -= 1
            if score > best_score:
                best = value
                best_score = score
    return best


def extract_non_gaap_eps(lines):
    best = None
    best_score = -1
    for line in lines[:600]:
        lower = line.lower()
        if not any(term in lower for term in ["eps", "earnings per share", "diluted per share"]):
            continue
        if "gaap" not in lower and "adjusted" not in lower:
            continue
        if any(term in lower for term in ["outlook", "guidance", "expects", "expected", "forecast"]):
            continue
        for match in EPS_RE.finditer(line):
            value = parse_decimal(match.group("value"))
            if value is None:
                continue
            score = 1
            if "non-gaap" in lower or "non gaap" in lower:
                score += 4
            if "diluted" in lower:
                score += 2
            if "earnings per share" in lower or "eps" in lower:
                score += 2
            if "gaap" in lower and "non-gaap" not in lower and "non gaap" not in lower:
                score -= 1
            if abs(value) > 100:
                score -= 5
            if score > best_score:
                best = value
                best_score = score
    return best


def extract_guidance(text):
    chunks = re.split(r"\n{2,}|(?<=\.)\s+(?=[A-Z])", text or "")
    guidance_chunks = []
    for chunk in chunks:
        lower = chunk.lower()
        if any(term in lower for term in ["guidance", "outlook", "expects", "expect ", "forecast", "next quarter", "full year"]):
            if any(term in lower for term in ["revenue", "eps", "earnings", "margin", "income", "sales"]):
                guidance_chunks.append(chunk.strip())
        if len(" ".join(guidance_chunks)) > 1400:
            break
    return "\n".join(guidance_chunks)[:1600]


def extract_custom_metrics(lines, keywords):
    result = {}
    terms = [term.strip() for term in re.split(r"[,;\n]", keywords or "") if term.strip()]
    for term in terms:
        lower_term = term.lower()
        for line in lines:
            if lower_term in line.lower():
                result[term] = line[:400]
                break
    return result


def verify_with_deepseek(text, deterministic_payload, custom_metric_keywords=""):
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        return None

    client = OpenAI(
        api_key=api_key,
        base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
    )
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
    prompt = build_ai_prompt(text, deterministic_payload, custom_metric_keywords)

    last_error = None
    for _ in range(2):
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You extract earnings-release numbers with strict accuracy. "
                            "Return only JSON matching the requested schema. "
                            "Use null when a value is not explicitly stated."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0,
                max_tokens=1200,
                response_format={"type": "json_object"},
                extra_body={"thinking": {"type": "disabled"}},
            )
            content = response.choices[0].message.content or "{}"
            parsed = AIExtractionPayload.model_validate_json(content)
            return ExtractionPayload(
                actual_revenue_millions=parsed.actual_revenue_millions,
                actual_non_gaap_diluted_eps=parsed.actual_non_gaap_diluted_eps,
                guidance_text=parsed.guidance_text or "",
                custom_metrics=parsed.custom_metrics or {},
                ai_used=True,
                confidence=parsed.confidence,
                notes=parsed.notes,
            )
        except (ValidationError, json.JSONDecodeError, Exception) as exc:
            last_error = str(exc)
    return ExtractionPayload(
        ai_used=True,
        confidence=0.0,
        notes=f"DeepSeek extraction failed: {last_error}",
    )


def build_ai_prompt(text, deterministic_payload, custom_metric_keywords):
    deterministic_json = {
        "actual_revenue_millions": str(deterministic_payload.actual_revenue_millions)
        if deterministic_payload.actual_revenue_millions is not None
        else None,
        "actual_non_gaap_diluted_eps": str(deterministic_payload.actual_non_gaap_diluted_eps)
        if deterministic_payload.actual_non_gaap_diluted_eps is not None
        else None,
        "guidance_text": deterministic_payload.guidance_text,
        "custom_metrics": deterministic_payload.custom_metrics,
    }
    clipped_text = (text or "")[:18000]
    return f"""
Extract the current reported quarter actual revenue, non-GAAP diluted EPS, guidance/outlook, and custom metrics.

Rules:
- Revenue must be actual reported revenue, converted to millions.
- EPS must be non-GAAP diluted EPS. Prefer adjusted/non-GAAP diluted EPS over GAAP EPS.
- Guidance/outlook can be short text with the stated ranges or values.
- Do not infer missing values.
- Custom metric keywords: {custom_metric_keywords or "none"}

Return JSON:
{{
  "actual_revenue_millions": number|null,
  "actual_non_gaap_diluted_eps": number|null,
  "guidance_text": "string",
  "custom_metrics": {{"metric name": "value or source line"}},
  "confidence": number,
  "notes": "string"
}}

Deterministic extraction draft:
{json.dumps(deterministic_json)}

Release text:
{clipped_text}
""".strip()


def merge_extractions(deterministic_payload, ai_payload):
    if ai_payload is None:
        return deterministic_payload
    return ExtractionPayload(
        actual_revenue_millions=ai_payload.actual_revenue_millions
        if ai_payload.actual_revenue_millions is not None
        else deterministic_payload.actual_revenue_millions,
        actual_non_gaap_diluted_eps=ai_payload.actual_non_gaap_diluted_eps
        if ai_payload.actual_non_gaap_diluted_eps is not None
        else deterministic_payload.actual_non_gaap_diluted_eps,
        guidance_text=ai_payload.guidance_text or deterministic_payload.guidance_text,
        custom_metrics={**deterministic_payload.custom_metrics, **ai_payload.custom_metrics},
        ai_used=ai_payload.ai_used,
        confidence=max(deterministic_payload.confidence, ai_payload.confidence),
        notes="; ".join([note for note in [deterministic_payload.notes, ai_payload.notes] if note]),
    )
