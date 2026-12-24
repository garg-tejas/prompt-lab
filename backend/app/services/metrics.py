"""Judge scoring helpers. The model returns verdicts; the score is computed here."""

import json
from typing import List

# A valid judgment of an answer that makes no checkable claim (for example "I don't know").
# It is neither a score nor a judge failure.
NO_CLAIMS = "no_claims"


def split_context_chunks(context: str) -> List[str]:
    parts = [part.strip() for part in (context or "").split("\n\n") if part.strip()]
    if parts:
        return parts
    text = (context or "").strip()
    return [text] if text else []


def score_from_verdicts(verdicts: List[bool]) -> float | None:
    if not verdicts:
        return None
    return round(sum(1 for item in verdicts if item) / len(verdicts), 4)


def effective_score(score: float | None, human_score: float | None) -> float | None:
    if human_score is not None:
        return human_score
    return score


def summary_value(score):
    """The value a stored MetricScore contributes to a run summary."""
    value = effective_score(score.score, score.human_score)
    if value is None and getattr(score, "verdicts", None) == []:
        return NO_CLAIMS
    return value


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ValueError(f"Judge verdict is not a boolean: {value!r}")


def parse_verdict_payload(
    content: str, *, expected_count: int | None = None, allow_empty: bool = False
) -> dict:
    """Validate a judge reply. Anything ambiguous raises, so the caller retries it."""
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        start = content.find("{")
        end = content.rfind("}")
        if start == -1 or end == -1:
            raise
        data = json.loads(content[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("Judge response was not an object")

    items = data.get("verdicts")
    if not isinstance(items, list):
        raise ValueError("Judge response had no verdicts")
    if not items and not allow_empty:
        raise ValueError("Judge response had no verdicts")
    if expected_count is not None and len(items) != expected_count:
        raise ValueError(f"Judge returned {len(items)} verdicts, expected {expected_count}")

    verdicts = []
    for item in items:
        if not isinstance(item, dict) or "pass" not in item:
            raise ValueError("Judge verdict was malformed")
        verdicts.append(
            {"statement": str(item.get("statement") or ""), "pass": _as_bool(item["pass"])}
        )

    explanation = str(data.get("explanation") or "")
    passed = sum(1 for item in verdicts if item["pass"])
    detail = f"{passed}/{len(verdicts)} passed" if verdicts else "No checkable claims"
    return {
        "score": score_from_verdicts([item["pass"] for item in verdicts]),
        "explanation": f"{detail}. {explanation}".strip(),
        "verdicts": verdicts,
    }


def regression_drops(current: dict, history: List[dict], threshold: float) -> List[dict]:
    """Compare current means to the average of earlier run means."""
    drops = []
    for name, stats in current.items():
        if not isinstance(stats, dict) or stats.get("mean") is None:
            continue
        baselines = []
        for previous in history:
            before = (previous or {}).get(name)
            if isinstance(before, dict) and before.get("mean") is not None:
                baselines.append(before["mean"])
        if not baselines:
            continue
        baseline = sum(baselines) / len(baselines)
        delta = round(baseline - stats["mean"], 4)
        if delta >= threshold:
            drops.append(
                {
                    "metric": name,
                    "previous": round(baseline, 4),
                    "current": stats["mean"],
                    "drop": delta,
                    "baseline_runs": len(baselines),
                }
            )
    return drops
