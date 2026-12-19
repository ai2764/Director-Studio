import ThemeToggle from "../../shared/ThemeToggle";
import { useEffect, useState } from "react";
import { DirectorStudioMark } from "../../shared/components/DirectorStudioMark";
import { Icon, Player } from "./Player";
import { base, duration, post, size, useSetup, type Setup, type Shot } from "./setup";
import { CustomSetup, modelName } from "./CustomSetup";
import "./first-shot.css";
import { ServiceSetup } from "./ServiceSetup";

function Progress({ s, job }: { s: Setup; job?: Shot }) {
  const [since] = useState(Date.now);
  const preparing = ["checking", "downloading", "paused"].includes(s.phase);
  const active = job && ["queued", "uploading", "running"].includes(job.status);
  const total = s.work_bytes ?? s.total;
  const percent = preparing && total ? 100 * s.done / total : active ? job.progress : undefined;
  const value = percent == null ? undefined : Math.max(0, Math.min(100, Math.floor(percent)));
  return <div className="fs-progress">
    <div>{preparing ? <>
      {s.phase === "checking" ? "Checking files" : "Download"}
      {" "}{size(s.done)} / {size(total)}
    </> :
      s.phase === "director" ? "Loading Qwen3.8 27B" : s.waiting ? "Waiting for free GPU memory" : job?.status === "queued" ? "In queue" :
        active ? "Generating video" : "Starting the camera"}
      <strong>{value != null && value + "%"}</strong>
    </div>
    {preparing && s.active && <small>{modelName(s.active)}</small>}
    <progress max={100} value={value} aria-label="Progress" />
    {s.phase !== "paused" && <small>Elapsed {duration(s.elapsed ?? (Date.now() - since) / 1000)}</small>}
  </div>;
}

function usePreview(file?: File) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!file) return;
    const preview = URL.createObjectURL(file);
    setUrl(preview);
    return () => URL.revokeObjectURL(preview);
  }, [file]);
  return url;
}

export function FirstShot() {
  const state = useSetup();
  const { status: s, pending, offline, error, submit, refresh, setError } = state;
  const [folder, setFolder] = useState<string>();
  const [browsing, setBrowsing] = useState(false);
  const [played, setPlayed] = useState("");
  const [compose, setCompose] = useState(false);
  const [file, setFile] = useState<File>();
  const [movement, setMovement] = useState("push");
  const preview = usePreview(file);
  const job = s?.shots.at(-1);
  const clips = s?.shots.filter(j => j.status === "succeeded" && j.url) ?? [];
  const first = clips[0];
  const failed = s?.phase === "failed" || (s?.phase === "ready" &&
    (job?.status === "failed" || job?.status === "cancelled"));
  const blocked = s?.phase === "blocked";
  const paused = s?.phase === "paused";
  const busy = !!s && !failed && !paused && !blocked && (s.phase !== "ready" ||
    (!!job && ["queued", "uploading", "running"].includes(job.status)));
  const setup = !first && !busy && !paused && !compose;
  const hasPlayed = clips.some(c => c.id === played);
  const cast = !compose && !s?.custom;
  const name = s?.custom ? "Your film" : "Tao & Mia";
  const modelsOnly = !!s?.intent && s.intent !== "create";
  const heading = compose ? "Your own scene" :
    paused ? "Download paused" :
    failed ? (first ? "First shot saved" : "Let’s try again") :
    s?.phase === "director" ? "Checking AI Director" :
    busy && modelsOnly ? (s?.intent === "verify" ? "Verifying files" : "Preparing models") :
    busy ? (s.phase === "downloading" ? "Getting ready" :
      first ? "Creating shot two" : "Creating your shot") :
    clips.length > 1 ? "Both shots saved" :
    first ? "First shot saved" : "Set up your first shot";

  async function browse() {
    setBrowsing(true);
    setError("");
    try {
      const path = await post("browse");
      if (path) setFolder(path);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Paste your model folder path.");
    } finally {
      setBrowsing(false);
    }
  }

  function start(fields: Record<string, string | File> = {}) {
    return submit("start", { consent: "true", ...fields });
  }

  function resume(retry = false) {
    if (modelsOnly && s?.intent) {
      return start({ intent: s.intent, ...(s.target ? { target: s.target } : {}) });
    }
    return start({ ...(retry ? { retry: "true" } : {}), ...(first ? { source_id: first.id } : {}) });
  }

  if (s?.services) return <ServiceSetup s={s} state={state} />;
  return <div className="fs-page" lang="en">
    <header>
      <span className="fs-brand"><DirectorStudioMark />Director Studio</span>
      {s?.comfy_url && <a href={s.comfy_url} target="_blank" rel="noopener noreferrer">Open ComfyUI ↗</a>}
      {!first && <span className="fs-local">One-Click Installer</span>}
      {first && <a data-testid="full-studio" href="/">Full studio ↗</a>}
      <ThemeToggle />
    </header>
    <main>
      <section className="fs-screen">
        {first && !compose ? <Player key={clips.at(-1)!.id} clips={clips} onPlayed={setPlayed} /> :
          <>
            <div className="fs-film">
              {cast ? <div className="fs-cast">
                {["Tao", "Mia"].map((name, index) => <figure key={name}>
                  <img src={base + "/image?actor=" + name} alt={name} />
                  <figcaption><b>{name}</b>{"Picture " + (index + 1)}</figcaption>
                </figure>)}
              </div> : preview ? <img src={preview} alt="Your image" /> :
                <span><Icon name="image" />{file?.name || "Your image"}</span>}
            </div>
            <div className="fs-caption"><Icon name="image" />{cast ?
              <><strong>Tao &amp; Mia</strong> · Ref2VA sample</> :
              "Starting image"}</div>
          </>}
      </section>
      <section className="fs-copy">
        <div className="fs-label"><Icon name={first && !busy && !compose ? "check" : "film"} />
          {compose ? "New project" : busy || first || paused ? name : "First-time setup"}
        </div>
        <h1 aria-live="polite">{heading}</h1>
        {!s && !offline && <p>Checking this computer…</p>}
        {offline && <p role="alert">Reconnecting to Director Studio…</p>}
        {s && <>
          {compose ? <>
            <p>Choose a picture and a camera move. Your previous project stays in the studio.</p>
            <label>Image<input type="file" accept="image/jpeg,image/png,image/webp" onChange={e => setFile(e.target.files?.[0])} /></label>
            <label>Camera movement
              <select value={movement} onChange={e => setMovement(e.target.value)}>
                <option value="push">Slow push in</option>
                <option value="pan">Pan sideways</option>
                <option value="orbit">Orbit the subject</option>
              </select>
            </label>
            <button className="fs-primary" disabled={!file || pending || offline} onClick={async () => {
              if (file && await start({ file, movement })) setCompose(false);
            }}><Icon name="camera" />Create video</button>
            <button disabled={pending} onClick={() => { setCompose(false); setError(""); }}>Cancel</button>
          </> : <>
            {s.result && !busy && !blocked && !first && <p role="status" className="fs-success">
              {s.result === "prepare" ? "All models verified. Create your shot whenever you’re ready." :
                s.result === "verify" ? "Local files verified. No files downloaded." :
                (s.target ? modelName(s.target) : "File") + " verified and ready."}
            </p>}
            {setup && !s.result && !blocked && !failed && !s.custom && <p>Make a 5-second video with sound to check your setup.</p>}
            {(blocked || failed) && <p role="alert">{s.error || job?.error || (first ?
              "Shot two couldn’t finish. You can replay the first shot or try again." :
              "Setup couldn’t finish. Check this computer and try again.")}</p>}
            {(setup || blocked || failed) && <div className="fs-info">
              <div><Icon name="chip" /><span>{s.gpu.replace("NVIDIA GeForce ", "")}
                {s.vram_mib ? " · " + Math.round(s.vram_mib / 1024) + " GB VRAM" : ""}
                {s.supported === false ? "" : " · " + (s.low_vram ? "Low VRAM · experimental" : s.memory === "shared" ? "Shared GPU" : "Auto memory")}</span></div>
              {s.director && <div><Icon name="camera" /><span>AI Director · Qwen3.8 27B</span></div>}
              <div><Icon name="save" /><span>{s.missing ? size(s.missing) + " to download" : "Models on this PC"}
                {s.files.length > 0 && " · " + s.files.filter(f => f.present).length + " of " + s.files.length + " found"}</span></div>
              <div className="fs-capacity"><span>{size(s.required ?? s.missing + 2e9)} needed · {size(s.free)} free</span></div>
              {folder === undefined ? <div><Icon name="drive" /><span title={s.folder}>{s.folder}</span>
                <button className="fs-link" onClick={() => setFolder(s.folder)}>Change</button></div> :
                <form onSubmit={async e => {
                  e.preventDefault();
                  if (!browsing && await submit("folder", { folder })) setFolder(undefined);
                }}>
                  <input aria-label="Model folder" value={folder} onChange={e => setFolder(e.target.value)} required />
                  <button type="button" disabled={pending || browsing} onClick={browse}>{browsing ? "Choosing…" : "Browse"}</button>
                  <button disabled={pending || browsing}>Save</button>
                  <button type="button" disabled={browsing} onClick={() => { setFolder(undefined); setError(""); }}>Cancel</button>
                </form>}
              {folder !== undefined && <small>Choose an empty folder or the folder containing diffusion_models, loras, text_encoders, vae and llm.</small>}
              <CustomSetup s={s} submit={submit} disabled={pending || offline || folder !== undefined}
                error={error} clearError={() => setError("")} readOnly={busy || paused} />
            </div>}
            {(busy || paused) && <>
              <p>{paused ? "Your download progress is saved." :
                s.phase === "director" ? "Checking the local model before continuing. This can take a few minutes." :
                modelsOnly ? "Keep Director Studio open. No video will be created." :
                first ? "Continuing from the end of shot one with new sound." :
                "Your video will play here when it’s ready. Keep Director Studio running."}</p>
              <Progress s={s} job={job} />
              {(s.phase === "downloading" || (s.phase === "checking" && s.missing > 0) || paused) && <button className="fs-primary" disabled={pending || offline}
                onClick={() => paused ? resume() : submit("pause")}>
                <Icon name={paused ? "play" : "pause"} />{paused ? "Resume download" : "Pause download"}
              </button>}
              {paused && <button className="fs-own" disabled={pending || offline} onClick={() =>
                submit("options", { memory: s.memory ?? "auto", source: s.source ?? "huggingface" })}>Return to setup</button>}
              <CustomSetup s={s} submit={submit} disabled={pending || offline}
                error={error} clearError={() => setError("")} readOnly />
            </>}
            {blocked ? <button className="fs-primary" onClick={refresh}>Check again</button> :
              failed ? <button className="fs-primary" disabled={pending || offline} onClick={() => resume(true)}>
                Try again</button> :
              setup ? <>
                <button className="fs-primary" disabled={pending || offline || folder !== undefined} onClick={() => start()}>
                  <Icon name="camera" />{s.missing ? "Agree, download & create" : "Agree & create first shot"}
                </button>
                <small>Setup downloads all required files automatically. Review licenses in Custom setup.</small>
              </> : first && !busy && !paused && <>
                <p>{clips.length > 1 ? "Shot two picks up where the first ends, with its own sound. Watch them together or save each clip." :
                  !hasPlayed ? "Play your video to see what happens next." :
                  s.custom ? "Continue from the last frames with fresh sound." :
                  "Now it’s Mia’s turn. Keep both references and continue from the last frames of Tao’s shot."}</p>
                {clips.length === 1 && hasPlayed && <button className="fs-primary" disabled={pending || offline} onClick={() => start({ source_id: first.id })}>
                  <Icon name="camera" />Create the next shot
                </button>}
              </>}
            {first && s.director && !busy && !paused && !failed && !blocked &&
              <CustomSetup s={s} submit={submit} disabled={pending || offline}
                error={error} clearError={() => setError("")} />}
            {first && !busy && !paused && (hasPlayed || failed) && <button className="fs-own" disabled={pending} onClick={() => {
              setFile(undefined); setCompose(true); setError("");
            }}><Icon name="image" />Use my own image</button>}
          </>}
        </>}
        {error && <p role="alert">{error}</p>}
      </section>
    </main>
    <footer><span><Icon name="lock" />Created on this PC. Your images stay here.</span>
      <span>Powered by Tela</span>
    </footer>
  </div>;
}
