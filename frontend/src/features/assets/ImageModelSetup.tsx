import { useEffect, useState } from "react";
import { base, post, size, type ModelFile } from "../first-shot/setup";
import type { GenerationKind } from "../library/LibraryPage";
import "./image-models.css";

type Status = {
  files: ModelFile[];
  folder: string;
  source: string;
  missing: number;
  free: number;
  blocked?: string;
  transfer: {
    kind?: GenerationKind;
    phase: string;
    active?: string;
    done: number;
    work_bytes: number;
    error?: string;
  };
};

export function ImageModelSetup({ kind, onReady }: {
  kind: GenerationKind;
  onReady: (kind: GenerationKind) => void;
}) {
  const [data, setData] = useState<Status>();
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [scan, setScan] = useState(0);
  const action = `assets/${kind}` as const;

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function check() {
      try {
        const res = await fetch(base + "/" + action, { signal: controller.signal, cache: "no-store" });
        // The first-shot router only exists in an installed Studio.
        if (res.status === 404) { if (!controller.signal.aborted) onReady(kind); return; }
        if (!res.ok) throw new Error();
        const status = await res.json();
        if (controller.signal.aborted) return;
        if (status.external || status.ready) { onReady(kind); return; }
        setData(status);
        if (["checking", "downloading"].includes(status.transfer.phase)) {
          timer = window.setTimeout(check, 1000);
        }
      } catch {
        if (!controller.signal.aborted) setError("Could not check the model folder. Reconnect to Studio and try again.");
      }
    }
    void check();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [action, kind, onReady, scan]);

  const transfer = data?.transfer;
  const busy = transfer?.phase === "checking" || transfer?.phase === "downloading";
  const own = transfer?.kind === kind;
  const verify = data?.files.every(file => file.present);
  const resume = data?.files.some(file => file.condition === "partial");
  async function start() {
    setPending(true);
    setError("");
    try {
      if (busy) await post(`${action}/pause`);
      else await post(action, verify ? { verify_only: "true" } : { consent: "true" });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Try again.");
    } finally {
      setPending(false);
      setScan(n => n + 1);
    }
  }

  return <section className="image-models" aria-label="Qwen Image setup">
    {!data && !error && <p role="status">Checking your model folder…</p>}
    {data && <>
      <small>OPTIONAL · BUNDLED COMFYUI</small>
      <h2>Set up Qwen Image for {kind === "actors" ? "actors" : "scenes and props"}</h2>
      <p>These files power image generation. You can always go back to the Library and import your own images.</p>
      <div className="image-model-totals">
        <div><strong>{size(data.missing)}</strong> to download</div>
        <div><strong>{data.files.filter(f => f.present).length} / {data.files.length}</strong> files found</div>
        <div><strong>{size(data.free)}</strong> free on disk</div>
      </div>
      <details>
        <summary>Files, folder and model licenses</summary>
        <p>Already have these files? Copy them into the matching subfolders, then choose Check again.</p>
        <code>{data.folder}</code>
        {data.files.map(file => <div className="image-model-file" key={file.path}>
          <a href={file.url.split("/resolve/")[0]} target="_blank" rel="noreferrer">{file.path} ↗</a>
          <span>{size(file.bytes)} · {file.condition}</span>
        </div>)}
      </details>
      {busy ? <div role="status">
        <p>{own ? transfer.phase === "checking" ? "Verifying" : "Downloading" : "Preparing " + transfer.kind} · {transfer.active}</p>
        <progress value={transfer.done} max={transfer.work_bytes} aria-label="Model preparation" />
        <p>You can return to the Library while this runs.</p>
      </div> : <p>{verify ? "Verify your local files once to open this workflow. No download needed."
        : "By downloading from " + (data.source === "mirror" ? "HF Mirror" : "Hugging Face") + ", you agree to the model licenses. Studio checks each file before use."}</p>}
    </>}
    {(error || data?.blocked || (own && transfer?.error)) &&
      <p role="alert">{error || data?.blocked || transfer?.error}</p>}
    <div className="image-model-actions">
      {data && (!busy || own) && <button type="button" disabled={pending || (!busy && !!data.blocked)} onClick={start}>
        {busy ? "Pause" : verify ? "Verify files" : data.missing === 0 ? "Finish verification" :
          (resume ? "Resume · " : "Download · ") + size(data.missing)}
      </button>}
      {(!busy || error) && <button type="button" disabled={pending} onClick={() => { setError(""); setScan(n => n + 1); }}>Check again</button>}
    </div>
  </section>;
}
