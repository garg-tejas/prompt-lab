import { useState } from "react";
import { useParams } from "react-router-dom";
import { useResource } from "@/hooks/useResource";
import { BackButton, LoadError } from "@/components/workbench";
import { Input } from "@/components/ui/input";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Dataset } from "@/types/eval";
import { Database } from "lucide-react";

export function DatasetDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [query, setQuery] = useState("");
  const [offset, setOffset] = useState(0);
  const pageSize = 50;
  const { data: dataset, loading, error, reload } = useResource<Dataset>(`/api/v1/datasets/${id}?offset=${offset}&limit=${pageSize}`);

  if (loading) {
    return (
      <div className="container py-8 text-sm text-muted-foreground font-mono animate-pulse">
        Loading dataset...
      </div>
    );
  }

  if (!dataset) {
    return <div className="container py-8 space-y-6"><BackButton to="/datasets" /><LoadError what="Dataset" error={error} onRetry={reload} /></div>;
  }

  return (
    <div className="container py-8 space-y-6">
      <BackButton to="/datasets" />

      <div className="space-y-1">
        <div className="flex items-center gap-3">
          <Database className="h-5 w-5 text-primary" />
          <h1 className="text-3xl font-bold tracking-tight">{dataset.name}</h1>
        </div>
        {dataset.description && (
          <p className="text-muted-foreground">{dataset.description}</p>
        )}
        <div className="text-xs text-muted-foreground font-mono">
          {dataset.row_count} rows
        </div>
      </div>

      <Card className="border-border">
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Preview</CardTitle>
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Filter rows"
            aria-label="Filter rows"
            className="mt-2"
          />
        </CardHeader>
        <CardContent>
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Dataset rows">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-muted-foreground">
                  <th className="pb-2 pr-4 font-medium">#</th>
                  <th className="pb-2 pr-4 font-medium">Question</th>
                  <th className="pb-2 pr-4 font-medium">Context</th>
                  <th className="pb-2 pr-4 font-medium">Expected Answer</th>
                  <th className="pb-2 font-medium">Extras</th>
                </tr>
              </thead>
              <tbody>
                {dataset.rows
                  ?.filter((row) => {
                    const haystack = `${row.question} ${row.context} ${row.expected_answer ?? ""} ${JSON.stringify(row.extras ?? {})}`.toLowerCase();
                    return haystack.includes(query.trim().toLowerCase());
                  })
                  .map((row, idx) => (
                  <tr
                    key={row.id}
                    className="border-b border-border/50 last:border-0"
                  >
                    <td className="py-2 pr-4 font-mono text-muted-foreground">
                      {offset + idx + 1}
                    </td>
                    <td className="py-2 pr-4 max-w-xs truncate">
                      {row.question}
                    </td>
                    <td className="py-2 pr-4 max-w-xs truncate">
                      {row.context}
                    </td>
                    <td className="py-2 pr-4 max-w-xs truncate">
                      {row.expected_answer || "—"}
                    </td>
                    <td className="py-2 max-w-xs truncate font-mono text-xs text-muted-foreground">
                      {row.extras && Object.keys(row.extras).length
                        ? Object.entries(row.extras).map(([key, value]) => `${key}=${value}`).join(", ")
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="mt-2 flex items-center justify-between text-xs text-muted-foreground">
            <span>
              {offset + 1}–{Math.min(offset + pageSize, dataset.row_count)} of {dataset.row_count}
            </span>
            <span className="flex gap-3">
              <button
                className="disabled:opacity-50"
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset(Math.max(0, offset - pageSize))}
              >
                Previous
              </button>
              <button
                className="disabled:opacity-50"
                type="button"
                disabled={offset + pageSize >= dataset.row_count}
                onClick={() => setOffset(offset + pageSize)}
              >
                Next
              </button>
            </span>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
