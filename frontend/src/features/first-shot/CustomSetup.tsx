import { useRef, useState } from "react";
import { base, post, size, type ModelFile, type Setup, type useSetup } from "./setup";

const labels: Record<string, string> = {
  diffusion_models: "Singularity · Ref2VA",
  loras: "Pika H3 Flex · LoRA",
  text_encoders: "Qwen3-VL · Text encoder",
};

export function modelName(path: string) {
  const group = path.split("/")[0];
  if (path.includes("mmproj-")) return "Vision · Qwen image projector";
  if (group === "llm") return "Qwen3.8 27B · AI Director";
  if (labels[group]) return labels[group];
  if (path.includes("audio")) return "Audio VAE · FP32";
  return path.includes("fp16") ? "Video VAE · FP16" : "Video VAE · INT8";
}

type Props = {
  s: Setup;
  submit: ReturnType<typeof useSetup>["submit"];
  readOnly?: boolean;
  disabled: boolean;
  error: string;
  clearError: () => void;
};

function FileRow({ file, canDownload, download }: {
  file: ModelFile;
  canDownload: boolean;
  download: () => void;
}) {
  const [copied, setCopied] = useState("");
  const repo = file.url.split("/resolve/")[0];
  const status = {
    verified: "Verified",
    found: "Found",
    partial: file.left ? size(file.left) + " left" : "Ready to check",
    missing: size(file.bytes),
    conflict: "Check file",
  }[file.condition];
  return <details className="fs-model">
    <summary>{modelName(file.path)}<span data-state={file.condition}>{status}</span></summary>
    {file.path.startsWith("loras/") &&
      <p>This six-step preset requires Pika H3 Flex at strength 1.0. Other LoRAs cannot replace it.</p>}
    {file.condition === "conflict" &&
      <p role="alert">Move the conflicting file or choose a different folder. Setup keeps your original file.</p>}
    <code>{file.path}</code>
    <p>{size(file.bytes)} · SHA-256</p>
    <code>{file.sha256}</code>
    <div className="fs-file-actions">
      <a href={repo} target="_blank" rel="noreferrer">Model terms ↗</a>
      <a href={file.url.replace("/resolve/", "/blob/")} target="_blank" rel="noreferrer">Exact file ↗</a>
      <button onClick={async () => {
        try {
          await navigator.clipboard.writeText(file.path);
          setCopied("Copied");
        } catch { setCopied("Select the path above to copy it"); }
      }}>{copied || "Copy path"}</button>
    </div>
    {!file.present && file.condition !== "conflict" && canDownload &&
      <button className="fs-primary" onClick={download}>Agree &amp; download only this file · {size(file.left)}</button>}
  </details>;
}

export function CustomSetup({ s, submit, disabled, error, clearError, readOnly }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const found = s.files.filter(f => f.present).length;
  const [testing, setTesting] = useState(false);
  const [reply, setReply] = useState("");
  const [testError, setTestError] = useState("");
  const assistant = s.files.find(f => f.path.startsWith("llm/") && !f.path.includes("mmproj-"));
  const locked = testing || disabled || !!readOnly || s.supported === false;
  const source = s.source ?? "huggingface";
  const memory = s.memory ?? "auto";
  async function begin(intent: "single" | "verify" | "prepare", target?: string) {
    if (await submit("start", { intent, consent: intent === "verify" ? "false" : "true",
      ...(target ? { target } : {}) })) dialog.current?.close();
  }
  return <>
    <button className="fs-custom" disabled={disabled} onClick={() => {
      clearError();
      setReply("");
      setTestError("");
      dialog.current?.showModal();
    }}>{readOnly ? "Download details and licenses" : "Custom setup"} <span>›</span></button>
    <dialog ref={dialog} aria-labelledby="fs-settings-title" className="fs-settings">
      <div className="fs-dialog-title">
        <h2 id="fs-settings-title">{readOnly ? "Download details" : "Custom setup"}</h2>
        <button aria-label="Close" onClick={() => dialog.current?.close()}>×</button>
      </div>
      <div className="fs-controls">
        {s.low_vram ? <div>GPU memory<p>Low VRAM · automatic</p></div> : <label>GPU memory
          <select value={memory} disabled={locked} onChange={e => void submit("options", { memory: e.target.value, source })}>
            <option value="auto">Auto · recommended</option>
            <option value="shared">Shared GPU · up to 12 GB</option>
          </select>
        </label>}
        <label>Download source
          <select value={source} disabled={locked} onChange={e => void submit("options", { memory, source: e.target.value })}>
            <option value="huggingface">Hugging Face</option>
            <option value="mirror">HF Mirror · third party</option>
          </select>
        </label>
      </div>
      <p>{s.low_vram ? "The 8 GB profile uses a 6 GB video budget. Close other GPU apps before rendering. Allow 32 GB of system RAM or more, preferably 48 GB." :
        memory === "auto" ? "Tela adapts to free GPU memory, up to 16 GB." :
        "Reserves more memory for other apps. Rendering may take longer."} Changes save automatically.</p>
      {source === "mirror" && <p>Downloads use hf-mirror.com. Setup checks every file against the original SHA-256.</p>}
      {s.director && !s.services?.llm && <>
        <h3>AI Director <span>Required</span></h3>
        <strong>Qwen3.8 27B{assistant && " · " + size(assistant.bytes)}</strong>
        {s.quantizations && s.quantization && <>
          <label>Quantization
            <select disabled={locked} value={s.quantization} onChange={e => {
              setReply(""); setTestError("");
              void submit("options", { memory, source, quantization: e.target.value });
            }}>
              {s.quantizations.map(q => <option key={q.id} value={q.id}>
                {q.id} · {size(q.bytes)}{q.default ? " · Default" : ""}{q.experimental ? " · Experimental" : ""}
              </option>)}
            </select>
          </label>
          {s.quantizations.find(q => q.id === s.quantization)?.experimental &&
            <p role="status">Experimental. Check longer shot plans and asset choices carefully.</p>}
          <p>Smaller files save memory but may reduce prompt quality. Setup downloads only your selection
            and keeps previous versions.{s.low_vram && " On 8 GB cards, the CPU also runs part of the model, so replies can take longer."}</p>
        </>}
        <p>Setup downloads and checks the local model automatically. llama.cpp runs it on this PC.
          On a single GPU, llama-swap unloads it before rendering and reloads it when you ask for help.</p>
        {assistant?.present && !readOnly && <>
          <button className="fs-link" disabled={locked || assistant.condition === "conflict"} onClick={async () => {
            setTesting(true); setReply(""); setTestError("");
            try { setReply(await post("director-test") || ""); }
            catch (e) { setTestError(e instanceof Error ? e.message : String(e)); }
            finally { setTesting(false); }
          }}>{testing ? "Testing on this PC…" : "Test AI Director"}</button>
          {reply && <p role="status"><strong>AI Director replied</strong> · {reply}</p>}
          {testError && <p role="alert">{testError}</p>}
        </>}
      </>}
      {s.services?.tela && <>
        <h3>Bundled Tela <span>Motion Context · 22 frames</span></h3>
        <p>This custom build needs all five Ref2VA files (53.5 GB) to generate video. The H3 text encoder is separate from AI Director.</p>
      </>}
      <h3>Required models <span>{found} of {s.files.length} found</span></h3>
      <code>{s.folder}</code>
      <p>Copy matching files to the paths below. Studio verifies managed files and downloads missing ones. Expand a file for manual options. Review the <a href={base + "/license"} target="_blank"
        rel="noreferrer">Tela license</a> and each model’s terms. Commercial use may be restricted.</p>
      {s.files.map(file => <FileRow key={file.path} file={file} canDownload={!locked}
        download={() => void begin("single", file.path)} />)}
      {error && <p role="alert">{error}</p>}
      {!readOnly && <>
        <div className="fs-file-actions">
          <button disabled={locked || !found} onClick={() => void begin("verify")}>Verify local files</button>
          <button onClick={() => dialog.current?.close()}>Back to setup</button>
        </div>
        <button className="fs-primary" disabled={locked || s.phase === "blocked"}
          onClick={() => void begin("prepare")}>Agree &amp; prepare models only{s.missing ? " · " + size(s.missing) : ""}</button>
        <small>Checks existing files and downloads what’s missing. No video will be created.</small>
      </>}
    </dialog>
  </>;
}
