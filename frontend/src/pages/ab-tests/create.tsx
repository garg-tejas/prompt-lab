import { useState } from "react";
import { useRegistry } from "@/hooks/useRegistry";
import { useNavigate } from "react-router-dom";
import { api, errorDetail } from "@/lib/api";
import { notify } from "@/components/notice";
import { Button } from "@/components/ui/button";
import { BackButton, LoadError } from "@/components/workbench";
import { RunPicker } from "@/components/run-picker";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EvalRunResponse } from "@/types/eval";
import { GitCompare } from "lucide-react";

export function ABTestCreatePage() {
  const navigate = useNavigate();
  const registry = useRegistry<EvalRunResponse>("/api/v1/eval-runs");
  const runs = registry.rows.filter((run) => run.status === "completed");
  const [selectedA, setSelectedA] = useState<EvalRunResponse | null>(null);
  const [selectedB, setSelectedB] = useState<EvalRunResponse | null>(null);
  const [name, setName] = useState("");
  const [primaryMetric, setPrimaryMetric] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async () => {
    if (!selectedA || !selectedB) return;
    setSubmitting(true);
    try {
      const res = await api.post("/api/v1/ab-tests", {
        name: name || `${selectedA.name} vs ${selectedB.name}`,
        eval_run_a_id: selectedA.id,
        eval_run_b_id: selectedB.id,
        primary_metric: primaryMetric || null,
      });
      navigate(`/ab-tests/${res.data.id}`);
    } catch (err) {
      console.error("Failed to create AB test", err);
      notify(errorDetail(err, "Failed to create A/B test"));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="container py-8 max-w-3xl mx-auto">
      <BackButton to="/ab-tests" className="mb-8" />

      <h1 className="text-3xl font-bold tracking-tight mb-2">New A/B Test</h1>
      <p className="text-muted-foreground mb-8">
        Pick two completed eval runs to compare.
      </p>

      <div className="space-y-6">
        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Select Run A</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2 max-h-64 overflow-y-auto">
              <RunPicker runs={runs} selected={selectedA} taken={selectedB} onSelect={setSelectedA} />
              {registry.loading && <div className="text-sm text-muted-foreground">Loading runs...</div>}
              {registry.error && <LoadError what="Runs" onRetry={registry.refresh} />}
              {!registry.loading && !registry.error && runs.length === 0 && (
                <div className="text-sm text-muted-foreground">
                  No completed eval runs available. Run an evaluation first.
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Select Run B</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2 max-h-64 overflow-y-auto">
              <RunPicker runs={runs} selected={selectedB} taken={selectedA} onSelect={setSelectedB} />
            </div>
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Configuration</CardTitle>
          </CardHeader>
          <CardContent>
            <label className="block space-y-2">
              <span className="block text-sm font-medium">Test Name</span>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., v1.0 vs v1.1 faithfulness"
              />
            </label>
            <div className="mt-4 space-y-2">
              <label className="text-sm font-medium" htmlFor="primary-metric">
                Primary metric (decides the winner)
              </label>
              <select
                id="primary-metric"
                className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm"
                value={primaryMetric}
                onChange={(e) => setPrimaryMetric(e.target.value)}
              >
                <option value="">Automatic: answer correctness if references exist</option>
                <option value="answer_correctness">Answer correctness</option>
                <option value="faithfulness">Faithfulness</option>
                <option value="answer_relevance">Answer relevance</option>
              </select>
            </div>
          </CardContent>
        </Card>

        <div className="flex items-center gap-2">
          <Button
            disabled={!selectedA || !selectedB || submitting}
            onClick={handleSubmit}
            className="gap-2"
          >
            <GitCompare className="h-4 w-4" />
            {submitting ? "Starting..." : "Run Comparison"}
          </Button>
        </div>
      </div>
    </div>
  );
}
