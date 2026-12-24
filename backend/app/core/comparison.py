"""Deterministic paired comparison of recorded scores; never calls a model."""
import math

from app.core.stats import holm_adjust, paired_stats


QUALITY_METRICS = {
    "faithfulness", "answer_relevance", "context_precision", "context_recall",
    "answer_correctness",
}
# Only these depend on the model's answer, so only these can tell two prompts apart. The
# context metrics judge the dataset's own question and context, which both runs share.
# Ordered by preference when the caller names no primary metric.
DECISION_METRICS = ("answer_correctness", "faithfulness", "answer_relevance")
LOWER_IS_BETTER = {
    "latency_ms", "estimated_cost", "judge_cost", "input_tokens", "output_tokens", "total_tokens",
}
CONDITIONAL_METRICS = {"context_recall", "answer_correctness"}


def matching_eligibility(summary_a: dict, summary_b: dict) -> dict:
    """Use only matching evaluation-time manifests, never today's dataset rows."""
    manifest_a = summary_a.get("metric_eligible_rows")
    manifest_b = summary_b.get("metric_eligible_rows")
    if not isinstance(manifest_a, dict) or not isinstance(manifest_b, dict):
        return {}
    result = {}
    for name in CONDITIONAL_METRICS:
        rows_a, rows_b = manifest_a.get(name), manifest_b.get(name)
        if not isinstance(rows_a, list) or not isinstance(rows_b, list):
            continue
        if not all(isinstance(row, str) for row in rows_a + rows_b):
            continue
        if len(rows_a) != len(set(rows_a)) or len(rows_b) != len(set(rows_b)):
            continue
        if set(rows_a) == set(rows_b):
            result[name] = rows_a
    return result


def metric_direction(name: str) -> str | None:
    if name in LOWER_IS_BETTER:
        return "lower"
    if name in QUALITY_METRICS:
        return "higher"
    return None


def _numeric(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _decide(metrics: dict, primary: str | None, guardrails: list, row_complete: bool) -> tuple[str, str]:
    label = (primary or "").replace("_", " ")
    if primary is None or primary not in metrics or metrics[primary]["n"] == 0:
        return "tie", f"No overall winner: no paired scores for {label or 'any answer-dependent metric'}."
    if not row_complete:
        return "tie", "No overall winner: the two runs did not both evaluate every row."
    if metrics[primary]["coverage_status"] == "unknown":
        return "tie", f"No overall winner: these runs did not record which rows {label} applies to."
    if metrics[primary]["coverage_status"] != "complete":
        return "tie", f"No overall winner: {label} is missing scores for some rows."
    winner = metrics[primary]["winner"]
    if winner == "tie":
        return "tie", f"No overall winner: the difference in {label} is not statistically significant."
    for name in guardrails:
        worse = metrics[name]["winner"] not in ("tie", winner)
        if worse and metrics[name]["p_value_adjusted"] < 0.05:
            return "tie", f"No overall winner: {label} favours {winner.upper()} but {name.replace('_', ' ')} is significantly worse."
    return winner, f"{winner.upper()} wins on {label}, the primary metric, and no other answer metric is significantly worse."


def compare_scores(scores_a: dict, scores_b: dict, expected_a=None, expected_b=None, *, eligible_rows=None, primary_metric=None) -> tuple:
    """Keep raw A-B deltas, orient winners, and expose all omitted observations.

    One primary metric decides the overall winner. It must be fully covered and its
    difference significant, and no other answer-dependent metric may be significantly worse
    after Holm correction; such a trade-off is reported as a tie.
    """
    rows_a, rows_b = set(scores_a), set(scores_b)
    union = sorted(rows_a | rows_b)
    common = rows_a & rows_b
    eligible_rows = eligible_rows or {}
    names = sorted({name for rows in (scores_a, scores_b) for values in rows.values() for name in values} | set(eligible_rows))
    metrics = {}
    for name in names:
        # Conditional metrics require the original evaluation applicability
        # manifest. An absent score alone cannot distinguish inapplicability
        # (no reference answer) from scoring failure.
        eligibility_known = name in eligible_rows or name not in CONDITIONAL_METRICS
        eligible = set(eligible_rows[name]) if name in eligible_rows else set(union)
        valid_a = {row for row in rows_a & eligible if _numeric(scores_a[row].get(name))}
        valid_b = {row for row in rows_b & eligible if _numeric(scores_b[row].get(name))}
        paired = sorted(valid_a & valid_b)
        stats = paired_stats([scores_a[row][name] - scores_b[row][name] for row in paired])
        direction = metric_direction(name)
        if direction == "lower" and stats["winner"] != "tie":
            stats["winner"] = "b" if stats["winner"] == "a" else "a"
        elif direction is None:
            stats["winner"] = "tie"
        stats.update({
            "direction": direction,
            "available_a": len(valid_a), "available_b": len(valid_b),
            "excluded_row_ids": sorted(eligible - set(paired)),
            "coverage_status": ("complete" if set(paired) == eligible else "incomplete") if eligibility_known else "unknown",
            "expected_eligible": len(eligible) if eligibility_known else None,
            "missing_score_row_ids": sorted(eligible - set(paired)) if eligibility_known else None,
            "not_applicable_row_ids": sorted(set(union) - eligible) if eligibility_known else None,
        })
        metrics[name] = stats

    coverage = {
        "observed_a": len(rows_a), "observed_b": len(rows_b),
        "expected_a": expected_a, "expected_b": expected_b,
        "paired_rows": len(common), "union_rows": len(union),
        "only_a_row_ids": sorted(rows_a - rows_b),
        "only_b_row_ids": sorted(rows_b - rows_a),
        "missing_results_a": max(0, expected_a - len(rows_a)) if expected_a is not None else None,
        "missing_results_b": max(0, expected_b - len(rows_b)) if expected_b is not None else None,
    }
    row_complete = (
        expected_a is not None and expected_b is not None
        and expected_a == expected_b == len(common) == len(union)
    )
    metric_statuses = {metric["coverage_status"] for metric in metrics.values()}
    metric_coverage = "incomplete" if "incomplete" in metric_statuses else "unknown" if "unknown" in metric_statuses else "complete"
    decisive = [name for name in DECISION_METRICS if name in metrics and metrics[name]["expected_eligible"] != 0]
    primary = primary_metric or (decisive[0] if decisive else None)
    guardrails = {name: metrics[name]["p_value"] for name in decisive if name != primary and metrics[name]["p_value"] is not None}
    for name, adjusted in holm_adjust(guardrails).items():
        metrics[name]["p_value_adjusted"] = round(adjusted, 6)
    overall, reason = _decide(metrics, primary, list(guardrails), row_complete)
    coverage["complete"] = row_complete
    coverage["metric_coverage"] = metric_coverage
    summary = {
        "metrics": metrics, "coverage": coverage,
        "overall_winner": overall,
        "overall_method": "primary_metric_with_holm_guardrails",
        "primary_metric": primary,
        "decision_note": reason,
        "a_wins": sum(metric["winner"] == "a" for metric in metrics.values()),
        "b_wins": sum(metric["winner"] == "b" for metric in metrics.values()),
        "total_samples": len(common),
    }
    per_sample = []
    for row in union:
        wins = {"a": 0, "b": 0, "tie": 0}
        missing = []
        not_applicable = []
        for name in names:
            if name in eligible_rows and row not in eligible_rows[name]:
                not_applicable.append(name)
                continue
            a, b = scores_a.get(row, {}).get(name), scores_b.get(row, {}).get(name)
            direction = metric_direction(name)
            if not _numeric(a) or not _numeric(b) or direction is None:
                missing.append(name)
                continue
            if a == b:
                wins["tie"] += 1
            else:
                wins["a" if (a > b) == (direction == "higher") else "b"] += 1
        per_sample.append({"dataset_row_id": row, "wins": wins, "excluded_metrics": missing, "not_applicable_metrics": not_applicable})
    return summary, per_sample
