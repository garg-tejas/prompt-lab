#!/usr/bin/env bash
# Does PromptLab's LLM judge agree with running the SQL?
#
# Written before the first model call.
#   Data     400 Spider dev questions (seeded sample, seed 7). The reference answer is the gold SQL.
#   Arms     prompts/direct.txt and prompts/plan.txt (plan, then SQL, in one call), on two models.
#            The judge and the execution check both get the extracted SQL only.
#   Judge    answer_correctness, the metric the app decides on for datasets with references.
#   Truth    Spider's execution evaluator (test-suite-sql-eval, DISTINCT ignored).
#   H1       Planning first lowers execution accuracy, as nl2sql's separate planning call did.
#   H2       The judge agrees with execution on fewer than 90% of answers.
#   Primary  Agreement between "judge passed" (answer_correctness = 1) and "execution matched",
#            pooled over every answer.
#   Also     False pass and false fail rates, Cohen's kappa, and the direct-vs-plan difference
#            and decision for each model, by the judge and by execution.
#
# Usage: HF_TOKEN=... studies/spider/run.sh <dataset.jsonl> [extra `promptlab run` options]
set -euo pipefail
cd "$(dirname "$0")"
data=$(realpath "$1"); shift

run() {  # prompt, model, price, output name
  uv run --project ../../backend promptlab run "prompts/$1.txt" --dataset "$data" \
    --model "$2" --price "$3" \
    --judge openai/gpt-oss-120b:deepinfra --judge-price 0.037,0.17 \
    --base-url https://router.huggingface.co/v1 --api-key-env HF_TOKEN \
    --metrics answer_correctness --answer last-code-block \
    --max-cost 0.20 --out "results/$4.json" "${@:5}"
}

for prompt in direct plan; do
  run "$prompt" meta-llama/Llama-3.1-8B-Instruct:deepinfra 0.02,0.04 "llama-8b-$prompt" "$@"
  run "$prompt" google/gemma-3-12b-it:deepinfra 0.05,0.15 "gemma-12b-$prompt" "$@"
done
