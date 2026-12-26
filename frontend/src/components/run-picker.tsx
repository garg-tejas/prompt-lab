import type { EvalRunResponse } from "@/types/eval";

/** One side of a comparison. The run already taken by the other side cannot be chosen. */
export function RunPicker({ runs, selected, taken, onSelect }: {
  runs: EvalRunResponse[];
  selected: EvalRunResponse | null;
  taken: EvalRunResponse | null;
  onSelect: (run: EvalRunResponse) => void;
}) {
  return runs.map((run) => (
    <button
      key={run.id}
      onClick={() => onSelect(run)}
      type="button"
      aria-pressed={selected?.id === run.id}
      disabled={taken?.id === run.id}
      className={`w-full text-left rounded-lg border p-3 transition-colors disabled:opacity-40 ${
        selected?.id === run.id
          ? "border-primary bg-primary/5"
          : "border-border hover:bg-secondary/30"
      }`}
    >
      <div className="font-medium text-sm">{run.name}</div>
      <div className="text-xs text-muted-foreground font-mono">
        {new Date(run.created_at).toLocaleDateString()}
      </div>
    </button>
  ));
}
