import { PageHeading } from "@/components/workbench";
import scores from "../../../studies/spider/results/scores.json";

const REPO = "https://github.com/garg-tejas/prompt-lab/blob/main/studies/spider";
const percent = (value: number) => `${(value * 100).toFixed(1)}%`;
const points = (value: number) => `${value > 0 ? "+" : ""}${(value * 100).toFixed(1)}`;
const difference = (d: { mean_diff: number; ci_95: number[] }) => `${points(d.mean_diff)} (${points(d.ci_95[0])} to ${points(d.ci_95[1])})`;

/** Read-only, needs no account or backend: the figures are the committed study results. */
export function StudyPage() {
  const { pooled, rows, models } = scores;
  return <div className="container">
    <PageHeading index="Saved study / read-only" title="Does the judge agree with running the SQL?" description={`${rows} Spider dev questions, two prompts on two models, ${pooled.answers.toLocaleString("en-US")} answers. An LLM judge scored each answer against the reference SQL; executing the SQL is the comparison.`} />
    <p role="note" className="mb-8 rounded-md border border-border bg-secondary px-4 py-3 text-sm">
      These are saved results from <a className="text-primary underline" href={`${REPO}/results/scores.json`}>studies/spider</a> in the repository, not a live workspace. Nothing here can be edited or re-run.
    </p>
    <p className="mb-8 max-w-2xl text-sm leading-relaxed">
      The judge passed an answer exactly when execution did on <strong>{percent(pooled.agreement)}</strong> of answers (Cohen&apos;s kappa {pooled.kappa.toFixed(2)}).
      It failed {percent(pooled.false_fail_rate)} of the answers execution found correct, and passed {percent(pooled.false_pass_rate)} of the answers execution found wrong.
    </p>
    <h2 className="mb-3 font-semibold">Each run</h2>
    <div className="lab-table-wrap mb-8" tabIndex={0} role="region" aria-label="Study results by run">
      <table className="lab-table">
        <thead><tr><th scope="col">Model / prompt</th><th scope="col">Execution accuracy</th><th scope="col">Judge mean score</th><th scope="col">Pass agreement</th><th scope="col">Kappa</th></tr></thead>
        <tbody>{Object.entries(models).flatMap(([model, entry]) => (["direct", "plan"] as const).map((prompt) => <tr key={`${model}-${prompt}`}>
          <td>{model} / {prompt === "plan" ? "plan first" : "SQL only"}</td><td>{percent(entry[prompt].execution_accuracy)}</td><td>{percent(entry[prompt].judge_mean)}</td><td>{percent(entry[prompt].agreement)}</td><td>{entry[prompt].kappa.toFixed(2)}</td>
        </tr>))}</tbody>
      </table>
    </div>
    <h2 className="mb-3 font-semibold">SQL only minus plan first, in points (95% CI)</h2>
    <div className="lab-table-wrap" tabIndex={0} role="region" aria-label="Difference between the two prompts">
      <table className="lab-table">
        <thead><tr><th scope="col">Model</th><th scope="col">By execution (accuracy)</th><th scope="col">By judge (mean score)</th></tr></thead>
        <tbody>{Object.entries(models).map(([model, entry]) => <tr key={model}>
          <td>{model}</td><td>{difference(entry.direct_minus_plan_by_execution)}</td><td>{difference(entry.direct_minus_plan_by_judge)}</td>
        </tr>)}</tbody>
      </table>
    </div>
    <p className="lab-footnote">One judge model on one task; it says nothing about prose answers. Execution is not ground truth either. <a className="text-primary underline" href={`${REPO}/run.sh`}>Protocol</a></p>
  </div>;
}
