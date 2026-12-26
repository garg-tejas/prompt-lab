import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

const ACTIVE = ["pending", "running", "retrying"];

/**
 * One API record, keeping a failed request distinct from an empty result.
 * With `pollMs`, a record whose status is still active is fetched again, and so
 * is one whose refresh failed; the last good copy stays on screen meanwhile.
 */
export function useResource<T>(path: string, pollMs?: number) {
  const [state, setState] = useState<{ path: string; data: T | null; error: unknown }>({ path, data: null, error: null });
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    let active = false;
    const load = async () => {
      try {
        const { data } = await api.get<T>(path, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ path, data, error: null });
        active = ACTIVE.includes((data as { status?: string }).status ?? "");
      } catch (error) {
        if (controller.signal.aborted) return;
        setState((current) => ({ path, data: current.path === path ? current.data : null, error }));
      }
      if (pollMs && active) timer = window.setTimeout(load, pollMs);
    };
    setState((current) => ({ ...current, error: null }));
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [path, pollMs, revision]);

  const setData = useCallback((update: (data: T) => T) => {
    setState((current) => (current.data ? { ...current, data: update(current.data) } : current));
  }, []);
  const current = state.path === path;
  const data = current ? state.data : null;
  const error = current ? state.error : null;
  return { data, error, loading: data === null && !error, reload, setData };
}
