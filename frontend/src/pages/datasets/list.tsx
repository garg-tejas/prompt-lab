import { Link } from "react-router-dom";
import { useRegistry } from "@/hooks/useRegistry";
import { LoadError } from "@/components/workbench";
import { api, errorDetail } from "@/lib/api";
import { notify } from "@/components/notice";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import type { Dataset } from "@/types/eval";
import { Database, Plus, Tag, Trash2 } from "lucide-react";

export function DatasetListPage() {
  const { rows: datasets, loading, error, refresh } = useRegistry<Dataset & { status?: string }>("/api/v1/datasets");

  const handleDelete = async (id: string) => {
    if (!confirm("Delete this dataset?")) return;
    try {
      await api.delete(`/api/v1/datasets/${id}`);
      refresh();
    } catch (err) {
      console.error("Failed to delete dataset", err);
      notify(errorDetail(err, "Failed to delete dataset"));
    }
  };

  return (
    <div className="container py-8">
      <div className="flex flex-wrap items-center justify-between gap-4 mb-8">
        <div>
          <h1 className="text-3xl font-bold tracking-tight">Datasets</h1>
          <p className="text-muted-foreground mt-1">
            Upload and manage evaluation datasets.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Button variant="outline" className="gap-2" asChild>
            <Link to="/datasets/synthetic">Synthetic</Link>
          </Button>
          <Button className="gap-2" asChild>
            <Link to="/datasets/upload">
              <Plus className="h-4 w-4" />
              Upload
            </Link>
          </Button>
        </div>
      </div>

      {loading ? (
        <div className="text-sm text-muted-foreground font-mono animate-pulse">
          Loading datasets...
        </div>
      ) : error ? (
        <LoadError what="Datasets" onRetry={refresh} />
      ) : datasets.length === 0 ? (
        <div className="text-sm text-muted-foreground">
          No datasets yet. Upload a CSV/JSON or generate synthetic data.
        </div>
      ) : (
        <div className="grid gap-4">
          {datasets.map((dataset) => (
            <Card
              key={dataset.id}
              className="border-border hover:bg-card/80 transition-colors"
            >
              <CardContent className="p-5">
                <div className="flex items-center justify-between">
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2">
                      <Database className="h-4 w-4 text-primary" />
                      <h3 className="font-semibold text-base"><Link to={`/datasets/${dataset.id}`} className="hover:underline">{dataset.name}</Link></h3>
                      {dataset.domain_tag && (
                        <span className="inline-flex items-center gap-1 rounded-md bg-secondary px-1.5 py-0.5 text-xs text-secondary-foreground">
                          <Tag className="h-3 w-3" />
                          {dataset.domain_tag}
                        </span>
                      )}
                    </div>
                    {dataset.description && (
                      <p className="text-sm text-muted-foreground">
                        {dataset.description}
                      </p>
                    )}
                    <div className="text-xs text-muted-foreground font-mono">
                      {dataset.row_count} rows
                    </div>
                  </div>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="text-destructive hover:text-destructive"
                    aria-label={`Delete ${dataset.name}`}
                    onClick={() => handleDelete(dataset.id)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </CardContent>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
