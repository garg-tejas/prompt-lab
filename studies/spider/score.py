"""Set the judge's verdicts against running the SQL, and repeat both A/B decisions.

uv run --project ../../backend --with sqlparse --with tqdm --with nltk python score.py \
    <dataset.jsonl> <spider database dir> <checkout of taoyds/test-suite-sql-eval>

Makes no model calls. Writes results/scores.json.
"""
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from app.cli import compare_runs, last_code_block, load_dataset
from app.core.stats import paired_stats

HERE = Path(__file__).resolve().parent
MODELS, PROMPTS = ("llama-8b", "gemma-12b"), ("direct", "plan")


def executor(databases: Path, checkout: Path):
    """Spider's exec_eval on a throwaway copy: it opens databases read-write."""
    sys.path.insert(0, str(checkout))
    from exec_eval import eval_exec_match

    scratch = Path(tempfile.mkdtemp(prefix="spider-db-"))

    def match(gold: str, predicted: str, db_id: str) -> bool:
        if not re.match(r"\s*\(?\s*(select|with)\b", predicted, re.IGNORECASE):
            return False
        if not (scratch / db_id).exists():
            shutil.copytree(databases / db_id, scratch / db_id)
        try:
            return bool(eval_exec_match(
                db=str(scratch / db_id / f"{db_id}.sqlite"), p_str=predicted, g_str=gold,
                plug_value=False, keep_distinct=False, progress_bar_for_each_datapoint=False,
            ))
        except Exception:  # its own SQL rewriting can fail on a malformed prediction
            return False

    return match


def agreement(pairs: list) -> dict:
    """pairs of (judge passed, execution matched)."""
    n = len(pairs)
    both = sum(j and e for j, e in pairs)
    neither = sum(not j and not e for j, e in pairs)
    false_pass = sum(j and not e for j, e in pairs)
    false_fail = sum(e and not j for j, e in pairs)
    p_judge, p_exec = (both + false_pass) / n, (both + false_fail) / n
    chance = p_judge * p_exec + (1 - p_judge) * (1 - p_exec)
    observed = (both + neither) / n
    return {
        "answers": n,
        "agreement": round(observed, 4),
        "kappa": round((observed - chance) / (1 - chance), 4),
        "correct_by_execution": both + false_fail,
        "wrong_by_execution": neither + false_pass,
        "false_pass": false_pass,
        "false_fail": false_fail,
        "false_pass_rate": round(false_pass / (neither + false_pass), 4),
        "false_fail_rate": round(false_fail / (both + false_fail), 4),
    }


def main(dataset: Path, databases: Path, checkout: Path) -> None:
    rows = {str(row.id): row for row in load_dataset(dataset)}
    match = executor(databases.resolve(), checkout.resolve())
    broken_gold = [
        row.extras["spider_index"] for row in rows.values()
        if not match(row.expected_answer, row.expected_answer, row.extras["db_id"])
    ]
    report = {"rows": len(rows), "gold_failing_against_itself": broken_gold, "models": {}}
    pooled, table = [], []
    for model in MODELS:
        runs = {p: json.loads((HERE / f"results/{model}-{p}.json").read_text()) for p in PROMPTS}
        verdicts, entry = {}, {}
        for prompt, run in runs.items():
            verdicts[prompt] = {}
            for record in run["rows"]:
                score = record["scores"]["answer_correctness"]
                if score is None:  # judge failure: counted below, not scored
                    continue
                row = rows[record["id"]]
                ok = match(row.expected_answer, last_code_block(record["output"]),
                           row.extras["db_id"])
                verdicts[prompt][record["id"]] = (score == 1.0, ok, score)
                table.append({"run": f"{model}-{prompt}", "spider_index": row.extras["spider_index"],
                              "judge": score, "execution": ok})
            pairs = [(j, e) for j, e, _ in verdicts[prompt].values()]
            pooled += pairs
            entry[prompt] = {
                **agreement(pairs),
                "execution_accuracy": round(sum(e for _, e in pairs) / len(pairs), 4),
                "judge_mean": round(sum(s for *_, s in verdicts[prompt].values()) / len(pairs), 4),
                "judge_pass_rate": round(sum(j for j, _ in pairs) / len(pairs), 4),
                "judge_errors": run["summary"]["judge_errors"],
                "rows_evaluated": len(run["rows"]),
                "cost_usd": run["summary"]["cost_usd"],
            }
        shared = sorted(set(verdicts["direct"]) & set(verdicts["plan"]))
        entry["direct_minus_plan_by_execution"] = paired_stats(
            [verdicts["direct"][i][1] - verdicts["plan"][i][1] for i in shared]
        )
        _, decision = compare_runs(runs["direct"], runs["plan"])
        judged = decision["metrics"]["answer_correctness"]
        entry["direct_minus_plan_by_judge"] = {
            k: judged[k] for k in ("mean_diff", "ci_95", "p_value", "n", "winner")
        }
        entry["judge_decision"] = decision["decision_note"]
        report["models"][model] = entry
    report["pooled"] = agreement(pooled)
    (HERE / "results/scores.json").write_text(json.dumps(report, indent=1) + "\n")
    Path(dataset).with_suffix(".verdicts.json").write_text(json.dumps(table))
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:4]))
