import { useState, useEffect } from "react";
import { useRegistry } from "@/hooks/useRegistry";
import { useNavigate } from "react-router-dom";
import { api } from "@/lib/api";
import { notify } from "@/components/notice";
import { Button } from "@/components/ui/button";
import { BackButton, LoadError } from "@/components/workbench";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Prompt, PromptVersion } from "@/types";
import type { Dataset, ModelEndpoint } from "@/types/eval";
import { Play } from "lucide-react";

export function EvalWizardPage() {
  const navigate = useNavigate();
  const promptList = useRegistry<Prompt & { status?: string }>("/api/v1/prompts");
  const datasetList = useRegistry<Dataset & { status?: string }>("/api/v1/datasets");
  const modelList = useRegistry<ModelEndpoint & { status?: string }>("/api/v1/models");
  const { rows: prompts } = promptList;
  const { rows: datasets } = datasetList;
  const { rows: models } = modelList;
  const lists = [promptList, datasetList, modelList];

  const [selectedPrompt, setSelectedPrompt] = useState<Prompt | null>(null);
  const [versions, setVersions] = useState<PromptVersion[]>([]);
  const [selectedVersion, setSelectedVersion] = useState<PromptVersion | null>(null);
  const [selectedDataset, setSelectedDataset] = useState<Dataset | null>(null);
  const [selectedModel, setSelectedModel] = useState<ModelEndpoint | null>(null);
  const [selectedJudge, setSelectedJudge] = useState<ModelEndpoint | null>(null);

  const [name, setName] = useState("");
  const [sampleSize, setSampleSize] = useState("");
  const [concurrency, setConcurrency] = useState("4");
  const [submitting, setSubmitting] = useState(false);

  // The prompt list carries only the latest version, so the full history is fetched on selection.
  const selectedPromptId = selectedPrompt?.id;
  useEffect(() => {
    if (!selectedPromptId) return;
    const controller = new AbortController();
    setVersions([]);
    api
      .get<Prompt>(`/api/v1/prompts/${selectedPromptId}`, { signal: controller.signal })
      .then((r) => setVersions(r.data.versions ?? []))
      .catch((err) => {
        if (controller.signal.aborted) return;
        console.error("Failed to load prompt versions", err);
        notify("Failed to load prompt versions");
      });
    return () => controller.abort();
  }, [selectedPromptId]);

  const handleSubmit = async () => {
    if (!selectedPrompt || !selectedVersion || !selectedDataset || !selectedModel || !selectedJudge) return;
    setSubmitting(true);
    try {
      const res = await api.post("/api/v1/eval-runs", {
        name: name || `${selectedPrompt.name} eval`,
        prompt_id: selectedPrompt.id,
        prompt_version_id: selectedVersion.id,
        dataset_id: selectedDataset.id,
        model_id: selectedModel.id,
        judge_model_id: selectedJudge.id,
        config: {
          sample_size: sampleSize ? parseInt(sampleSize) : null,
          concurrency: concurrency ? parseInt(concurrency) : 4,
          retry_count: 2,
        },
      });
      navigate(`/runs/${res.data.id}`);
    } catch (err) {
      console.error("Failed to create eval run", err);
      notify("Failed to create eval run");
    } finally {
      setSubmitting(false);
    }
  };

  const canSubmit =
    selectedPrompt &&
    selectedVersion &&
    selectedDataset &&
    selectedModel &&
    selectedJudge;

  return (
    <div className="container py-8 max-w-3xl mx-auto">
      <BackButton to="/runs" className="mb-8" />

      <h1 className="text-3xl font-bold tracking-tight mb-2">New Eval Run</h1>
      <p className="text-muted-foreground mb-8">
        Configure your evaluation pipeline step by step.
      </p>

      {lists.some((list) => list.error) && <LoadError what="Your prompts, datasets or models" onRetry={() => lists.forEach((list) => list.refresh())} />}

      <div className="space-y-6">
        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">1. Select Prompt & Version</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="grid gap-2">
              {prompts.map((p) => (
                <button
                  key={p.id}
                  aria-pressed={selectedPrompt?.id === p.id}
                  onClick={() => {
                    setSelectedPrompt(p);
                    setSelectedVersion(null);
                  }}
                  className={`text-left rounded-lg border p-3 transition-colors ${
                    selectedPrompt?.id === p.id
                      ? "border-primary bg-primary/5"
                      : "border-border hover:bg-secondary/30"
                  }`}
                >
                  <div className="font-medium text-sm">{p.name}</div>
                  <div className="text-xs text-muted-foreground">
                    {p.version_count} versions
                  </div>
                </button>
              ))}
            </div>

            {selectedPrompt && (
              <div className="space-y-2">
                <div className="text-sm font-medium">Select Version</div>
                <div className="flex flex-wrap gap-2">
                  {versions.map((v) => (
                    <button
                      key={v.id}
                      aria-pressed={selectedVersion?.id === v.id}
                      onClick={() => setSelectedVersion(v)}
                      className={`rounded-md border px-2.5 py-1 text-xs font-mono transition-colors ${
                        selectedVersion?.id === v.id
                          ? "border-primary bg-primary/10 text-primary"
                          : "border-border hover:bg-secondary/30"
                      }`}
                    >
                      {v.version_hash} {v.tag ? `(${v.tag})` : ""}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">2. Select Dataset</CardTitle>
          </CardHeader>
          <CardContent>
            <div className="grid gap-2">
              {datasets.map((d) => (
                <button
                  key={d.id}
                  aria-pressed={selectedDataset?.id === d.id}
                  onClick={() => setSelectedDataset(d)}
                  className={`text-left rounded-lg border p-3 transition-colors ${
                    selectedDataset?.id === d.id
                      ? "border-primary bg-primary/5"
                      : "border-border hover:bg-secondary/30"
                  }`}
                >
                  <div className="font-medium text-sm">{d.name}</div>
                  <div className="text-xs text-muted-foreground">
                    {d.row_count} rows {d.domain_tag ? `· ${d.domain_tag}` : ""}
                  </div>
                </button>
              ))}
              {!datasetList.loading && !datasetList.error && datasets.length === 0 && (
                <div className="text-sm text-muted-foreground">
                  No datasets available. Create one first.
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">3. Select Models</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <div className="text-sm font-medium">Target Model</div>
              <div className="grid gap-2">
                {models
                  .filter((m) => !m.is_judge)
                  .map((m) => (
                    <button
                      key={m.id}
                      aria-pressed={selectedModel?.id === m.id}
                      onClick={() => setSelectedModel(m)}
                      className={`text-left rounded-lg border p-3 transition-colors ${
                        selectedModel?.id === m.id
                          ? "border-primary bg-primary/5"
                          : "border-border hover:bg-secondary/30"
                      }`}
                    >
                      <div className="font-medium text-sm">{m.name}</div>
                      <div className="text-xs text-muted-foreground font-mono">
                        {m.model_name} · {m.provider}
                      </div>
                    </button>
                  ))}
              </div>
            </div>

            <div className="space-y-2">
              <div className="text-sm font-medium">Judge Model</div>
              <div className="grid gap-2">
                {models
                  .filter((m) => m.is_judge)
                  .map((m) => (
                    <button
                      key={m.id}
                      aria-pressed={selectedJudge?.id === m.id}
                      onClick={() => setSelectedJudge(m)}
                      className={`text-left rounded-lg border p-3 transition-colors ${
                        selectedJudge?.id === m.id
                          ? "border-primary bg-primary/5"
                          : "border-border hover:bg-secondary/30"
                      }`}
                    >
                      <div className="font-medium text-sm">{m.name}</div>
                      <div className="text-xs text-muted-foreground font-mono">
                        {m.model_name} · {m.provider}
                      </div>
                    </button>
                  ))}
                {!modelList.loading && !modelList.error && models.filter((m) => m.is_judge).length === 0 && (
                  <div className="text-sm text-muted-foreground">
                    No judge models registered. Mark a model as judge in the model registry.
                  </div>
                )}
              </div>
            </div>
          </CardContent>
        </Card>

        <Card className="border-border">
          <CardHeader className="pb-2">
            <CardTitle className="text-base">4. Configuration</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3">
            <label className="block space-y-2">
              <span className="block text-sm font-medium">Run Name</span>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., v1.1 baseline eval"
              />
            </label>
            <label className="block space-y-2">
              <span className="block text-sm font-medium">Concurrent rows</span>
              <Input
                type="number"
                min={1}
                max={50}
                value={concurrency}
                onChange={(e) => setConcurrency(e.target.value)}
              />
            </label>
            <label className="block space-y-2">
              <span className="block text-sm font-medium">Sample Size (optional)</span>
              <Input
                type="number"
                min={1}
                value={sampleSize}
                onChange={(e) => setSampleSize(e.target.value)}
                placeholder="Leave empty to run on full dataset"
              />
            </label>
          </CardContent>
        </Card>

        <div className="flex items-center gap-2">
          <Button
            disabled={!canSubmit || submitting}
            onClick={handleSubmit}
            className="gap-2"
          >
            <Play className="h-4 w-4" />
            {submitting ? "Starting..." : "Start Evaluation"}
          </Button>
        </div>
      </div>
    </div>
  );
}
