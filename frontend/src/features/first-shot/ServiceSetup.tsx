import ThemeToggle from "../../shared/ThemeToggle";
import { waitForRestart } from "./setup";
import { useRef, useState } from "react";
import { DirectorStudioMark } from "../../shared/components/DirectorStudioMark";
import { CustomSetup, modelName } from "./CustomSetup";
import { base, post, size, type Setup, type useSetup } from "./setup";

type Services = NonNullable<Setup["services"]>;
type State = ReturnType<typeof useSetup>;

function Connections({ config, disabled, instance }: { config: Services; disabled: boolean; instance?: number }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [llm, setLLM] = useState(!!config.llm);
  const [vision, setVision] = useState(!!config.vision);
  const [comfy, setComfy] = useState(!!config.comfy);
  const [tela, setTela] = useState(config.tela);
  const [message, setMessage] = useState("");
  const [testing, setTesting] = useState(false);

  function fields(prefix: "llm" | "vision") {
    const visual = prefix === "vision";
    const keyed = visual ? config.vision_keyed : config.keyed;
    return <div className="fs-endpoints">
      <label>{visual ? "Vision" : "LLM"} API base URL
        <input required type="url" autoComplete="off" name={prefix} defaultValue={config[prefix]} placeholder="http://127.0.0.1:1234/v1" />
      </label>
      <label>Model ID<input required name={visual ? "vision_model" : "model"} defaultValue={visual ? config.vision_model : config.model} /></label>
      <label>API key<input type="password" autoComplete="new-password" name={visual ? "vision_key" : "key"}
        placeholder={keyed ? "Leave blank to keep" : "Optional"} /></label>
    </div>;
  }

  return <>
    <button className="fs-custom" disabled={disabled} onClick={() => {
      setLLM(!!config.llm); setVision(!!config.vision); setComfy(!!config.comfy); setTela(config.tela);
      setMessage(""); dialog.current?.querySelector("form")?.reset(); dialog.current?.showModal();
    }}>Existing services <span>›</span></button>
    <dialog className="fs-settings fs-services" ref={dialog} aria-label="Existing services" onCancel={e => { if (testing) e.preventDefault(); }}>
      <form autoComplete="off" onSubmit={async e => {
        e.preventDefault();
        const body = new FormData(e.currentTarget);
        body.set("tela", String(!comfy || tela));
        if (llm && config.keyed && !body.get("key") && body.get("llm") === config.llm) body.set("keep_key", "true");
        if (vision && config.vision_keyed && !body.get("vision_key") && body.get("vision") === config.vision) body.set("keep_vision_key", "true");
        setTesting(true); setMessage("");
        try {
          const res = await fetch(base + "/services", { method:"POST", headers:{"X-DS-Setup":"1"}, body });
          const result = await res.json();
          if (!res.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Check the service addresses.");
          if (!result.restart) { setMessage("Connections verified. Close to continue."); return; }
          setMessage("Connections verified. Restarting Studio…");
          await waitForRestart(instance);
        } catch (err) { setMessage(err instanceof Error ? err.message : "Could not apply settings."); }
        finally { setTesting(false); }
      }}>
        <div className="fs-dialog-title"><h2>Existing services</h2>
          <button type="button" disabled={testing} aria-label="Close services" onClick={() => dialog.current?.close()}>×</button>
        </div>
        <p>Choose the services you run. Studio manages the rest. Use trusted servers only. Prompts and images go to the selected services.</p>
        <fieldset disabled={testing}>
          <label><input type="checkbox" checked={llm} onChange={e=>setLLM(e.target.checked)}/>Use my LLM · OpenAI compatible</label>
          {llm && fields("llm")}
          <label><input type="checkbox" checked={vision} onChange={e=>setVision(e.target.checked)}/>Use a separate Vision API</label>
          {vision ? fields("vision") : <small>Vision uses {llm ? "the same model and API" : "the bundled Director with its image projector"}.</small>}
          <label><input type="checkbox" checked={comfy} onChange={e=>{setComfy(e.target.checked);setTela(!e.target.checked);}}/>Use my ComfyUI</label>
          {comfy && <>
            <label>ComfyUI URL<input type="url" required name="comfy" defaultValue={config.comfy} placeholder="http://127.0.0.1:8188" /></label>
            <label><input type="checkbox" checked={tela} onChange={e=>setTela(e.target.checked)}/>Also prepare bundled Tela · 53.5 GB</label>
          </>}
          <p>{!comfy || tela ? "Tela includes Motion Context. All five local video files are required." : "ComfyUI handles video. No Tela files will be checked or downloaded."}</p>
          <small>Test sends a short text prompt and a generated color chart. Saving changes restarts Studio.</small>
        </fieldset>
        {message && <p role="status">{message}</p>}
        <button className="fs-primary" disabled={testing}>{testing ? "Checking connections…" : "Test and save"}</button>
      </form>
    </dialog>
  </>;
}

function FilePaths({ s }: { s: Setup }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [feedback, setFeedback] = useState("");
  const labels = { found: "Found", verified: "Verified", missing: "Missing", partial: "Partial", conflict: "Check file" };
  async function copy(path: string) {
    try {
      await navigator.clipboard.writeText(path);
      setFeedback("Copied " + path);
    } catch {
      setFeedback("Select the path and press Ctrl+C to copy it.");
    }
  }
  return <>
    <button type="button" onClick={() => { setFeedback(""); dialog.current?.showModal(); }}>File names and paths</button>
    <dialog ref={dialog} className="fs-settings fs-paths" aria-label="File names and paths">
      <div className="fs-dialog-title">
        <h2>File names and paths</h2>
        <button type="button" aria-label="Close file list" onClick={() => dialog.current?.close()}>×</button>
      </div>
      <p>Start in your Studio model folder. Keep each subfolder and file name exactly as shown.</p>
      <code className="fs-root">{s.folder}</code>
      {["AI Director", "Tela"].map(group => {
        const files = s.files.filter(file => file.path.startsWith("llm/") === (group === "AI Director"));
        return files.length > 0 && <section key={group}>
          <h3>{group} <span>{files.length} {files.length === 1 ? "file" : "files"}</span></h3>
          {files.map(file => <div className="fs-path" key={file.path}>
            <div>
              <strong>{modelName(file.path)}</strong> · {size(file.bytes)} · {labels[file.condition]}
              <code>{file.path}</code>
            </div>
            <button type="button" aria-label={"Copy path for " + file.path} onClick={() => copy(file.path)}>Copy path</button>
          </div>)}
        </section>;
      })}
      <p>Found means the path and file size match. Run checks to verify the contents with SHA-256.</p>
      <div role="status">{feedback}</div>
    </dialog>
  </>;
}

export function ServiceSetup({ s, state }: { s: Setup; state: State }) {
  const config = s.services!;
  const { submit, pending, offline, error, setError } = state;
  const [folder, setFolder] = useState<string>();
  const [choosing, setChoosing] = useState(false);
  const busy = ["checking","downloading","director","starting"].includes(s.phase);
  const done = s.result === "setup" && s.phase === "ready";
  const paused = s.phase === "paused";
  const locked = pending || offline || busy || choosing;
  const tasks = [
    ["llm","AI Director",config.model || ("Qwen3.8 27B" + (s.quantization ? " · " + s.quantization : ""))],
    ["vision","Vision",config.vision_model || (config.llm ? "Same as Director" : "Image projector")],
    ["comfy","ComfyUI",config.comfy ? "External server" : "Bundled server"],
    ...(config.tela ? [["tela","Tela","Motion Context · 22 frames"]] : []),
  ];
  const run = () => submit("start", { intent: paused ? s.intent || "setup" : "setup", consent:"true", ...(paused && s.target ? {target:s.target}:{}) });
  const managed = s.files.length > 0;
  return <div className="fs-page fs-onboard" lang="en">
    <header><span className="fs-brand"><DirectorStudioMark/>Director Studio</span>
      {s.comfy_url && <a href={s.comfy_url} target="_blank" rel="noreferrer">Open ComfyUI ↗</a>}
      <ThemeToggle />
    </header>
    <main>
      <section className="fs-screen fs-welcome">
        <div className="fs-artwork">
          <img src="/director-agent-shot-board.png" alt="Director Studio robot holding a clapperboard"/>
        </div>
        <h2>Welcome to <em>Director Studio</em></h2>
        <p>Let’s get your first shot ready.</p>
      </section>
      <section className="fs-copy">
        <div className="fs-label">{s.platform || "Windows"} setup</div>
        <h1>{done ? "Studio is ready" : busy ? "Checking setup" : "Set up your studio"}</h1>
        <div className="fs-info">
          {tasks.map(([id,label,detail]) => <div key={id} className="fs-check">
            <b data-ready={s.checks?.includes(id)}>{s.checks?.includes(id) ? "✓" : s.active === id ? "…" : "○"}</b>
            <strong>{label}</strong><span>{detail}</span>
          </div>)}
          {managed && <>
            <div>{s.gpu.replace("NVIDIA GeForce ","")} {s.low_vram ? "· Low VRAM" : ""}</div>
            <div>{s.missing ? size(s.missing) + " to download" : "All files found"} · {s.files.filter(f=>f.present).length} of {s.files.length} managed files</div>
            <div>Studio model folder <button disabled={locked || paused} onClick={()=>setFolder(s.folder)}>Change</button></div>
            {folder === undefined ? <code title={s.folder}>{s.folder}</code> :
              <form onSubmit={async e=>{e.preventDefault();if(await submit("folder",{folder}))setFolder(undefined);}}>
                <input aria-label="Model folder" value={folder} onChange={e=>setFolder(e.target.value)} required/>
                <button type="button" disabled={locked} onClick={async()=>{setChoosing(true);try{const path=await post("browse");if(path)setFolder(path);}catch{setError("Paste the folder path.");}finally{setChoosing(false);}}}>Browse</button>
                <button disabled={locked}>{config.comfy ? "Save" : "Save and restart"}</button><button type="button" onClick={()=>setFolder(undefined)}>Cancel</button>
              </form>}
            <div className="fs-folder-meta">
              <small>{size(s.required || 0)} needed · {size(s.free)} free</small>
              {folder === undefined && <FilePaths s={s}/>}
            </div>
          </>}
        </div>
        {!managed && <p>All services are external. No local model checks or downloads.</p>}
        {config.tela && !busy && !done && <small>Tela needs five Ref2VA files (53.5 GB). All five are required for this preset.</small>}
        {busy && s.phase !== "director" && <div className="fs-progress">{s.phase === "checking" ? "Verifying files" : "Downloading"} · {size(s.done)} / {size(s.work_bytes || s.total)}
          <progress value={s.done} max={s.work_bytes || s.total || 1}/></div>}
        {s.waiting && <p>Waiting for free GPU memory…</p>}
        {!busy && !paused && <>
          <Connections key={s.instance} instance={s.instance} config={config} disabled={locked || folder !== undefined}/>
          {managed && <CustomSetup s={s} submit={submit} disabled={locked || folder !== undefined} error={error} clearError={()=>setError("")}/>}
        </>}
        {(error || s.error || offline) && <p role="alert">{error || s.error || "Reconnecting to Studio…"}</p>}
        {done ? <a className="fs-primary" href="/">Open Director Studio ↗</a> :
          !busy ? <button className="fs-primary" disabled={locked || s.phase==="blocked" || folder!==undefined} onClick={run}>
            {paused ? "Resume" : !managed ? "Run checks" : s.missing ? "Agree, download & check" : "Agree & run checks"}</button>
          : (s.phase === "downloading" || s.phase === "checking") && <button disabled={pending} onClick={()=>submit("pause")}>Pause</button>}
        {paused && <button onClick={()=>submit("options",{memory:s.memory||"auto",source:s.source||"huggingface"})}>Return to setup</button>}
        {!done && !busy && <small>Checks text, vision and a temporary ComfyUI preview{config.tela ? ", then starts Tela" : ""}. No video is rendered.{managed ? " Review licenses in Custom setup." : ""}</small>}
      </section>
    </main>
    <footer><span>Director Studio</span><span>{config.tela ? "Tela · Motion Context" : "ComfyUI"}</span></footer>
  </div>;
}
