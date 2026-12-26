import { useState } from "react";
import { api } from "@/lib/api";
import { notify } from "@/components/notice";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

interface PromptFormProps {
  onSuccess: () => void;
  onCancel: () => void;
}

export function PromptForm({ onSuccess, onCancel }: PromptFormProps) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [messagesText, setMessagesText] = useState("[]");
  const [systemContent, setSystemContent] = useState("");
  const [content, setContent] = useState("");
  const [commitMessage, setCommitMessage] = useState("");
  const [tags, setTags] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const variables = Array.from(
    new Set(
      `${systemContent}\n${messagesText}\n${content}`.match(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g) || []
    )
  );

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    let messages: { role: string; content: string }[] = [];
    try {
      const parsed = JSON.parse(messagesText || "[]");
      if (!Array.isArray(parsed)) throw new Error("messages must be a list");
      messages = parsed;
    } catch {
      notify("Few-shot messages must be a JSON list of {role, content}.");
      setSubmitting(false);
      return;
    }
    try {
      await api.post("/api/v1/prompts", {
        name,
        description: description || null,
        content,
        system_content: systemContent || null,
        messages,
        commit_message: commitMessage || "Initial version",
        tags: tags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      onSuccess();
    } catch (err) {
      console.error("Failed to create prompt", err);
      notify("Failed to create prompt");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <label className="block space-y-2">
          <span className="block text-sm font-medium">Name</span>
          <Input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g., RAG System Prompt"
            required
          />
        </label>
        <label className="block space-y-2">
          <span className="block text-sm font-medium">Tags (comma separated)</span>
          <Input
            value={tags}
            onChange={(e) => setTags(e.target.value)}
            placeholder="rag, summarization"
          />
        </label>
      </div>

      <label className="block space-y-2">
        <span className="block text-sm font-medium">Description</span>
        <Input
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          placeholder="What does this prompt do?"
        />
      </label>

      <label className="block space-y-2">
        <span className="block text-sm font-medium">System prompt</span>
        <Textarea
          value={systemContent}
          onChange={(e) => setSystemContent(e.target.value)}
          placeholder="Optional. Instructions that stay separate from the user turn. {{variable}} works here too."
          rows={4}
          className="font-mono text-sm"
        />
      </label>

      <label className="block space-y-2">
        <span className="block text-sm font-medium">Few-shot turns</span>
        <Textarea
          value={messagesText}
          onChange={(e) => setMessagesText(e.target.value)}
          placeholder='[{"role":"user","content":"Example"},{"role":"assistant","content":"Reply"}]'
          rows={3}
          className="font-mono text-sm"
        />
      </label>

      <label className="block space-y-2">
        <span className="block text-sm font-medium">User prompt</span>
        <Textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="You are a helpful assistant... Use {{variable}} for placeholders."
          rows={8}
          className="font-mono text-sm"
          required
        />
        {variables.length > 0 && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span>Detected variables:</span>
            {variables.map((v) => (
              <span
                key={v}
                className="rounded bg-secondary px-1.5 py-0.5 font-mono text-secondary-foreground"
              >
                {v}
              </span>
            ))}
          </div>
        )}
      </label>

      <label className="block space-y-2">
        <span className="block text-sm font-medium">Commit Message</span>
        <Input
          value={commitMessage}
          onChange={(e) => setCommitMessage(e.target.value)}
          placeholder="e.g., Initial version"
          required
        />
      </label>

      <div className="flex items-center gap-2 pt-2">
        <Button type="submit" disabled={submitting}>
          {submitting ? "Saving..." : "Save Prompt"}
        </Button>
        <Button type="button" variant="outline" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
