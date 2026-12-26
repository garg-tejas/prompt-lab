"""`promptlab run` and `promptlab compare`: the app's evaluation on files, without a server.

Rendering, model calls, judging, run summaries and the A/B decision are the same functions
the API and the Celery workers use. Only the storage differs: a run is a JSON file.

Exit status: 0 no regression, 1 the candidate is significantly worse, 2 no answer could be
given (bad input, too few rows evaluated, or runs that cannot be compared).
"""

import argparse
import asyncio
import csv
import hashlib
import json
import os
import re
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

from app.core.comparison import DECISION_METRICS, compare_scores, matching_eligibility
from app.core.dataset_snapshot import dataset_fingerprint
from app.core.judge_prompts import JUDGE_PROMPTS
from app.services.metrics import summary_value

# The pipeline (openai, SQLAlchemy) and the file parser (FastAPI) are imported where they are
# used, so --help, argument errors and comparing stored runs do not pay for loading them.

OK, REGRESSION, UNDECIDED = 0, 1, 2
METRICS = list(JUDGE_PROMPTS)
_CODE_BLOCK = re.compile(r"```[\w+-]*[ \t]*\n?(.*?)(?:```|\Z)", re.DOTALL)
_SCORE_FIELDS = ("latency_ms", "estimated_cost", "judge_cost", "input_tokens", "output_tokens")


class CLIError(Exception):
    pass


def last_code_block(text: str) -> str:
    """The last fenced block, or the whole reply when there is none."""
    blocks = [block.strip() for block in _CODE_BLOCK.findall(text) if block.strip()]
    return blocks[-1] if blocks else text.strip()


def load_dataset(path: Path) -> list:
    """CSV, JSON or JSONL with the columns the upload API takes. IDs depend only on the file."""
    from fastapi import HTTPException

    from app.services.file_parser import clean_rows, parse_csv_file, parse_json_file

    content = path.read_bytes()
    try:
        if path.suffix.lower() == ".csv":
            items = parse_csv_file(content)
        elif path.suffix.lower() == ".jsonl":
            lines = content.decode("utf-8-sig").splitlines()
            items = clean_rows(json.loads(line) for line in lines if line.strip())
        else:
            items = parse_json_file(content)
    except (HTTPException, ValueError, csv.Error) as exc:
        raise CLIError(f"{path}: {getattr(exc, 'detail', exc)}") from exc
    if not items:
        raise CLIError(f"{path}: no rows with a question and a context")
    return [
        SimpleNamespace(
            id=uuid.uuid5(uuid.NAMESPACE_URL, f"{index}:{json.dumps(item, sort_keys=True)}"),
            **item,
        )
        for index, item in enumerate(items)
    ]


def load_prompt(path: Path) -> SimpleNamespace:
    """A text file is the user message; a .json file may also set system_content and messages."""
    text = path.read_text(encoding="utf-8")
    data = json.loads(text) if path.suffix.lower() == ".json" else {"content": text}
    if not isinstance(data, dict) or not data.get("content"):
        raise CLIError(f"{path}: a prompt needs content")
    return SimpleNamespace(
        content=data["content"],
        system_content=data.get("system_content"),
        messages=data.get("messages") or [],
    )


def endpoint(name: str, base_url: str, key_env: str, price: str | None) -> SimpleNamespace:
    """A model for the pipeline. `price` is "input,output" in US dollars per million tokens."""
    key = os.environ.get(key_env)
    if not key:
        raise CLIError(f"Set {key_env} to the API key for {name}")
    try:
        cost_in, cost_out = (float(x) / 1000 for x in price.split(",")) if price else (0, 0)
    except ValueError as exc:
        raise CLIError(f"Price must be input,output per million tokens: {price!r}") from exc
    return SimpleNamespace(
        name=name,
        model_name=name,
        base_url=base_url,
        api_key=key,  # stored keys are encrypted; decrypt_secret passes plain ones through
        cost_per_1k_input=cost_in,
        cost_per_1k_output=cost_out,
    )


def _identity(args, prompt_path: Path, rows: list) -> dict:
    """What must match for stored rows to be reused."""
    from app.services import eval_service

    return {
        "promptlab_run": 1,
        "prompt": prompt_path.name,
        "prompt_sha256": hashlib.sha256(prompt_path.read_bytes()).hexdigest(),
        "model": args.model,
        "base_url": args.base_url,
        "judge_model": args.judge,
        "judge_base_url": args.judge_base_url or args.base_url,
        "judge_protocol": eval_service.JUDGE_PROTOCOL,
        "answer": args.answer,
        "judged_metrics": args.metrics,
        "dataset_fingerprint": dataset_fingerprint(rows),
    }


def _record(item: dict) -> dict:
    judgments = item["judgments"]
    return {
        "id": str(item["row"].id),
        "output": item["output"],
        "scores": {name: j["score"] for name, j in judgments.items()},
        # [] is a judged answer with no checkable claim, None a judge failure.
        "verdicts": {name: j["verdicts"] for name, j in judgments.items()},
        "latency_ms": round(item["latency_ms"], 1),
        "input_tokens": item["input_tokens"],
        "output_tokens": item["output_tokens"],
        "estimated_cost": round(item["cost"], 8),
        "judge_cost": round(item["judge_cost"], 8),
    }


def _judged_cleanly(record: dict) -> bool:
    return all(verdicts is not None for verdicts in record["verdicts"].values())


def _spent(records) -> float:
    return sum(r["estimated_cost"] + r["judge_cost"] for r in records)


def _write(path: Path, run: dict) -> None:
    """One row per line, so a committed run stays small and diffs by row."""
    head = {k: v for k, v in run.items() if k != "rows"}
    rows = ",\n".join(json.dumps(r, separators=(",", ":"), sort_keys=True) for r in run["rows"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'{json.dumps(head, indent=1)[:-2]},\n "rows": [\n{rows}\n]}}\n', "utf-8")


async def run_eval(args, prompt_path: Path, out: Path | None) -> dict:
    """Evaluate one prompt file. An existing output file for the same inputs is resumed."""
    from app.services import eval_service

    all_rows = load_dataset(args.dataset)
    rows = eval_service.sample_rows(all_rows, args.dataset.name, args.sample_size, args.seed)
    prompt = load_prompt(prompt_path)
    columns = eval_service.prompt_columns(prompt, rows)
    target = endpoint(args.model, args.base_url, args.api_key_env, args.price)
    judge = endpoint(
        args.judge,
        args.judge_base_url or args.base_url,
        args.judge_api_key_env or args.api_key_env,
        args.judge_price,
    )
    if args.max_cost is not None and not (args.price and args.judge_price):
        raise CLIError("--max-cost needs --price and --judge-price")

    identity = _identity(args, prompt_path, rows)
    records = {}
    if out and out.exists():
        previous = json.loads(out.read_text(encoding="utf-8"))
        if any(previous.get(key) != value for key, value in identity.items()):
            raise CLIError(f"{out} holds a run with other inputs; choose another --out")
        records = {r["id"]: r for r in previous["rows"]}

    pending = [r for r in rows if str(r.id) not in records or not _judged_cleanly(records[str(r.id)])]
    answer_filter = last_code_block if args.answer == "last-code-block" else None
    eligible = eval_service.eligibility_manifest(rows, args.metrics)

    def snapshot() -> dict:
        ordered = [records[str(r.id)] for r in rows if str(r.id) in records]
        scores: dict = {}
        for record in ordered:
            for name, score in record["scores"].items():
                stored = SimpleNamespace(
                    score=score, human_score=None, verdicts=record["verdicts"][name]
                )
                scores.setdefault(name, []).append(summary_value(stored))
        summary = eval_service._summarize(
            scores, len(rows), len(rows) - len(ordered), len(ordered), eligible,
            identity["dataset_fingerprint"],
        )
        summary.pop("metric_eligible_rows")
        summary["cost_usd"] = round(_spent(ordered), 6)
        return {**identity, "summary": summary, "metric_eligible_rows": eligible, "rows": ordered}

    for start in range(0, len(pending), args.concurrency):
        if args.max_cost is not None and _spent(records.values()) >= args.max_cost:
            print(f"stopped at --max-cost {args.max_cost}", file=sys.stderr)
            break
        results = await asyncio.gather(
            *[
                eval_service.evaluate_row(
                    row, columns, prompt, target, judge, args.retries, args.metrics, answer_filter
                )
                for row in pending[start : start + args.concurrency]
            ],
            return_exceptions=True,
        )
        for item in results:
            if isinstance(item, Exception):
                print(f"row failed: {type(item).__name__}: {item}", file=sys.stderr)
                continue
            records[str(item["row"].id)] = _record(item)
        if out:
            _write(out, snapshot())
        if sum(isinstance(item, Exception) for item in results) == len(results):
            print("stopped: every row in a batch failed", file=sys.stderr)
            break
    run = snapshot()
    if out:
        _write(out, run)
    return run


def coverage_problem(run: dict, min_coverage: float) -> str | None:
    total = run["summary"]["total_samples"]
    if len(run["rows"]) < min_coverage * total:
        return f"only {len(run['rows'])} of {total} rows were evaluated"
    for name, ids in run["metric_eligible_rows"].items():
        scored = sum(
            r["scores"].get(name) is not None or r["verdicts"].get(name) == [] for r in run["rows"]
        )
        if ids and scored < min_coverage * len(ids):
            return f"{name} was judged on only {scored} of {len(ids)} rows"
    return None


def compare_runs(a: dict, b: dict, primary: str | None = None) -> tuple[int, dict]:
    """A is the baseline, B the candidate. Refuses what the app's A/B test refuses."""
    for key, label in (
        ("dataset_fingerprint", "different rows"),
        ("judge_model", "different judge models"),
        ("judge_base_url", "different judge endpoints"),
        ("judge_protocol", "different judge instructions"),
        ("answer", "different answer extraction"),
    ):
        if a[key] != b[key]:
            raise CLIError(f"Runs cannot be compared: {label}")

    def scores(run):
        return {
            r["id"]: {**r["scores"], **{k: r[k] for k in _SCORE_FIELDS}} for r in run["rows"]
        }

    summary, _ = compare_scores(
        scores(a),
        scores(b),
        a["summary"]["total_samples"],
        b["summary"]["total_samples"],
        eligible_rows=matching_eligibility(a, b),
        primary_metric=primary,
    )
    metrics, primary = summary["metrics"], summary["primary_metric"]
    if primary not in metrics:
        return UNDECIDED, summary
    worse = [
        name
        for name in DECISION_METRICS
        if name in metrics
        and metrics[name]["winner"] == "a"
        and (name == primary or metrics[name].get("p_value_adjusted", 1) < 0.05)
    ]
    summary["regressions"] = worse
    if worse:
        return REGRESSION, summary
    decidable = summary["coverage"]["complete"] and metrics[primary]["coverage_status"] == "complete"
    return (OK if decidable else UNDECIDED), summary


def report_run(run: dict) -> str:
    summary = run["summary"]
    lines = [
        f"{run['prompt']} on {run['model']}: {len(run['rows'])}/{summary['total_samples']} rows, "
        f"{summary['judge_errors']} judge errors, ${summary['cost_usd']:.4f}"
    ]
    for name, stats in summary["metrics"].items():
        lines.append(f"  {name:20} mean {stats['mean']:.4f}  n={stats['n']}")
    return "\n".join(lines)


def report_comparison(status: int, summary: dict) -> str:
    lines = ["metric (baseline - candidate)   difference      95% CI              p"]
    for name, m in summary["metrics"].items():
        if m["mean_diff"] is None:
            continue
        ci = "[{:+.4f}, {:+.4f}]".format(*m["ci_95"]) if m["ci_95"] else "-"
        p = "-" if m["p_value"] is None else f"{m['p_value']:.4g}"
        lines.append(f"  {name:28} {m['mean_diff']:+.4f}  {ci:22} {p}")
    lines.append(summary["decision_note"])
    lines.append({OK: "PASS: no regression", REGRESSION: "FAIL: regression",
                  UNDECIDED: "UNDECIDED: incomplete coverage"}[status])
    return "\n".join(lines)


def _add_run_options(parser, required: bool) -> None:
    parser.add_argument("--dataset", type=Path, required=required, help="CSV, JSON or JSONL")
    parser.add_argument("--model", required=required, help="target model ID")
    parser.add_argument("--judge", required=required, help="judge model ID")
    parser.add_argument(
        "--base-url",
        default=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
        help="OpenAI-compatible endpoint (default: $OPENAI_BASE_URL)",
    )
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY", help="variable holding the key")
    parser.add_argument("--judge-base-url")
    parser.add_argument("--judge-api-key-env")
    parser.add_argument("--metrics", nargs="+", choices=METRICS, default=METRICS)
    parser.add_argument(
        "--answer",
        choices=("full", "last-code-block"),
        default="full",
        help="what the judge sees: the whole reply, or its last fenced code block",
    )
    parser.add_argument("--sample-size", type=int)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--min-coverage", type=float, default=0.95)
    parser.add_argument("--price", help="target input,output US$ per million tokens")
    parser.add_argument("--judge-price", help="judge input,output US$ per million tokens")
    parser.add_argument("--max-cost", type=float, help="stop a run at about this many US dollars")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="promptlab", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="evaluate one prompt file")
    run.add_argument("prompt", type=Path)
    run.add_argument("--out", type=Path, help="run file; rerun with the same one to resume")
    _add_run_options(run, required=True)
    compare = commands.add_parser("compare", help="paired comparison; exit 1 on a regression")
    compare.add_argument("baseline", type=Path, help="run file, or prompt file to evaluate")
    compare.add_argument("candidate", type=Path, help="run file, or prompt file to evaluate")
    compare.add_argument("--primary-metric", choices=METRICS)
    compare.add_argument("--out-dir", type=Path, help="where to keep runs made from prompt files")
    compare.add_argument("--json", type=Path, help="also write the comparison here")
    _add_run_options(compare, required=False)
    return parser


def _stored_run(path: Path) -> dict | None:
    if path.suffix.lower() != ".json":
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) and data.get("promptlab_run") == 1 else None


async def _dispatch(args) -> int:
    if args.concurrency < 1:
        raise CLIError("--concurrency must be at least 1")
    if args.command == "run":
        run = await run_eval(args, args.prompt, args.out)
        print(report_run(run))
        problem = coverage_problem(run, args.min_coverage)
        if problem:
            print(f"UNDECIDED: {problem}", file=sys.stderr)
            return UNDECIDED
        return OK

    runs = []
    for side, path in (("baseline", args.baseline), ("candidate", args.candidate)):
        run = _stored_run(path)
        if run is None:
            if not (args.dataset and args.model and args.judge):
                raise CLIError("Evaluating a prompt file needs --dataset, --model and --judge")
            out = args.out_dir / f"{side}.json" if args.out_dir else None
            run = await run_eval(args, path, out)
        print(report_run(run))
        runs.append(run)
    status, summary = compare_runs(*runs, primary=args.primary_metric)
    if status == OK:
        problems = [coverage_problem(run, args.min_coverage) for run in runs]
        status = UNDECIDED if any(problems) else OK
    print(report_comparison(status, summary))
    if args.json:
        args.json.write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    return status


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        status = asyncio.run(_dispatch(args))
    except (CLIError, ValueError, OSError) as exc:
        print(f"promptlab: {exc}", file=sys.stderr)
        status = UNDECIDED
    sys.exit(status)


if __name__ == "__main__":
    main()
