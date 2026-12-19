import { useCallback, useEffect, useRef, useState } from "react";

export type Shot = {
  id: string;
  status: "queued" | "uploading" | "running" | "failed" | "succeeded" | "cancelled";
  progress: number | null;
  url: string | null;
  error: string | null;
  source_id: string | null;
};

export type Intent = "setup" | "create" | "prepare" | "single" | "verify";
export type ModelFile = {
  path: string;
  bytes: number;
  url: string;
  sha256: string;
  present: boolean;
  condition: "found" | "verified" | "partial" | "missing" | "conflict";
  left: number;
};

export type Setup = {
  comfy_url?: string | null;
  intent?: Intent;
  result?: Intent;
  target?: string;
  active?: string;
  work_bytes?: number;
  director?: string;
  quantization?: string;
  quantizations?: { id: string; bytes: number; default: boolean; experimental?: boolean }[];
  platform?: string;
  instance?: number;
  checks?: string[];
  services?: {
    llm: string; model: string; keyed: boolean;
    vision: string; vision_model: string; vision_keyed: boolean;
    comfy: string; tela: boolean;
  };
  memory?: "auto" | "shared";
  source?: "huggingface" | "mirror";
  supported?: boolean;
  low_vram?: boolean;
  phase: "ready" | "checking" | "downloading" | "paused" | "director" | "starting" | "failed" | "blocked";
  error: string | null;
  gpu: string;
  vram_mib?: number | null;
  free: number;
  total: number;
  missing: number;
  done: number;
  required?: number;
  elapsed?: number;
  waiting?: boolean;
  folder: string;
  files: ModelFile[];
  project_id: string | null;
  custom: boolean;
  shots: Shot[];
};

export const base = "/api/first-shot";

export async function post(action: `assets/${string}` | "browse" | "director-test" | "start" | "folder" | "options" | "pause" | "played", fields?: Record<string, string | File>) {
  const body = fields && new FormData();
  if (body) for (const [key, value] of Object.entries(fields!)) body.append(key, value);
  const response = await fetch(base + "/" + action, {
    method: "POST", headers: { "X-DS-Setup": "1" }, body,
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : response.statusText);
  }
  if (action === "director-test") return (await response.json() as { reply: string }).reply;
  if (action === "folder" && (await response.json()).restart) return "restart";
  if (action === "browse") return (await response.json() as { folder: string }).folder;
}

export function useSetup() {
  const [status, setStatus] = useState<Setup>();
  const [offline, setOffline] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const poll = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    poll.current?.abort();
    const controller = new AbortController();
    poll.current = controller;
    try {
      const response = await fetch(base + "/status", { signal: controller.signal, cache: "no-store" });
      if (!response.ok) throw new Error(response.statusText);
      const data: Setup = await response.json();
      if (!controller.signal.aborted) {
        setStatus(data);
        setOffline(false);
      }
    } catch {
      if (!controller.signal.aborted) setOffline(true);
    } finally {
      if (poll.current === controller) poll.current = null;
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => { if (!poll.current) void refresh(); }, 1000);
    return () => {
      window.clearInterval(timer);
      poll.current?.abort();
    };
  }, [refresh]);

  async function submit(action: "start" | "folder" | "options" | "pause", fields?: Record<string, string | File>) {
    setPending(true);
    setError("");
    try {
      if (await post(action, fields) === "restart") {
        setOffline(true);
        await waitForRestart(status?.instance);
      }
      await refresh();
      return true;
    } catch (e) {
      setError(String(e instanceof Error ? e.message : e));
      return false;
    } finally {
      setPending(false);
    }
  }

  return { status, offline, pending, error, submit, refresh, setError };
}

export function size(bytes: number) {
  if (!bytes) return "0 GB";
  return bytes >= 1e9 ? (bytes / 1e9).toFixed(bytes < 10e9 ? 2 : 1) + " GB" : Math.ceil(bytes / 1e6) + " MB";
}

export function duration(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  return [Math.floor(whole / 60), whole % 60].map(n => String(n).padStart(2, "0")).join(":");
}

export async function waitForRestart(instance?: number) {
  for (let i=0; i<90; i++) {
    await new Promise(resolve => setTimeout(resolve, 1000));
    try {
      const next = await fetch(base + "/status", { cache: "no-store" });
      if (next.ok && (await next.json()).instance !== instance) { window.location.reload(); return; }
    } catch { /* The launcher reuses this port. */ }
  }
  throw new Error("Reopen Director Studio from your installation folder to apply the saved settings.");
}
