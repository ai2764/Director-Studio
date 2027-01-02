import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import type { Shot } from "../../shared/api/types";
import { promptReady } from "../../shared/shotWorkflowStatus";
import type { PromptCheck } from "./promptCheck";
import { getDirectorChatSession } from "./api";
import { WorkspaceMascot } from "./WorkspaceMascot";
import { cancelH3Job, getH3Job, getH3ProviderStatus, getLocalH3Resolutions, getShot, submitShot,
  type H3JobRecord, type H3Provider, type H3ProviderStatus, type LocalH3Resolution } from "../production/api";
import { initialH3Provider, telaShotIssue } from "../production/h3Providers";

const active = (status?: string) => ["queued", "uploading", "running"].includes(status || "");
const labels: Record<string, string> = { queued: "Queued", uploading: "Uploading", running: "Generating", succeeded: "Completed", failed: "Failed", cancelled: "Cancelled" };

export function ManualShotOutput({ shot, disabled, onSaved, check, promptWriting = false, generationRef, onProviderChange }: {
  shot: Shot; disabled: boolean; onSaved: (shot: Shot) => void;
  check?: PromptCheck | null; promptWriting?: boolean;
  generationRef?: Ref<{providerFor: (source: Shot) => H3Provider}>;
  onProviderChange?: (provider: H3Provider) => void;
}) {
  const [job, setJob] = useState<H3JobRecord | null>(null);
  const [provider, setProvider] = useState<H3Provider>("local");
  const [providerStatus, setProviderStatus] = useState<H3ProviderStatus | null>(null);
  const [resolutions, setResolutions] = useState<LocalH3Resolution[]>([]);
  const [resolution, setResolution] = useState("auto");
  const [sizeLoading, setSizeLoading] = useState(true);
  const sizeUrl = `/api/shot-workspace/projects/${shot.project_id}/resolution`;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [now, setNow] = useState(Date.now());
  const pendingKey = `ds.writeGenerate.${shot.id}`;
  const resumed = useRef(sessionStorage.getItem(pendingKey));
  const mounted = useRef(true);
  const onSavedRef = useRef(onSaved);
  onSavedRef.current = onSaved;
  useEffect(() => {
    mounted.current = true;
    void getH3ProviderStatus().then((status) => {
      if (mounted.current) { setProvider(initialH3Provider(status)); setProviderStatus(status); }
    }).catch((cause) => { if (mounted.current) setError(String(cause)); });
    void getLocalH3Resolutions().then((data) => {
      if (mounted.current) setResolutions(data.presets);
    }).catch((cause) => { if (mounted.current) setError(String(cause)); });
    return () => { mounted.current = false; };
  }, []);
  useEffect(() => { onProviderChange?.(provider); }, [onProviderChange, provider]);
  useEffect(() => {
    let current = true;
    setSizeLoading(true);
    void fetch(sizeUrl).then(async response => {
      if (!response.ok) throw new Error("Project size could not be loaded.");
      const data = await response.json() as {preset:string};
      if (current) setResolution(data.preset);
    }).catch(cause => {if(current) setError(String(cause));})
      .finally(() => {if(current) setSizeLoading(false);});
    return () => {current=false;};
  }, [sizeUrl]);
  async function changeSize(preset:string) {
    setSizeLoading(true); setError("");
    try {
      const response=await fetch(sizeUrl,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({preset})});
      if(!response.ok) throw new Error("Project size could not be saved.");
      const saved=await response.json() as {preset:string};
      setResolution(saved.preset);
    } catch(cause) {setError(String(cause));}
    finally {setSizeLoading(false);}
  }
  useEffect(() => {
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    setJob(null); setError("");
    if (!shot.h3_job_id) return;
    const jobId = shot.h3_job_id;
    async function poll() {
      try {
        const result = await getH3Job(jobId!);
        if (!current) return;
        setJob(result); setNow(Date.now()); setError("");
        if (active(result.status)) timer = setTimeout(poll, 1500);
        else {
          const latest = await getShot(shot.id);
          if (current && latest.h3_job_id === jobId) onSavedRef.current(latest);
        }
      } catch (cause) {
        if (current) { setError(String(cause)); timer = setTimeout(poll, 3000); }
      }
    }
    void poll();
    return () => { current = false; clearTimeout(timer); };
  }, [shot.id, shot.h3_job_id]);
  const running = active(job?.status) || (!job && active(shot.status));
  const providerIssue = provider === "tela" ? telaShotIssue(shot, providerStatus) : null;
  const ready = shot.refs.length > 0 && promptReady(shot.prompt_sections) && shot.meta?.material_review_pending !== true
    && (!check || check.valid);
  const video = job?.outputs.video?.url || job?.outputs.master?.url;
  const elapsed = job ? Math.max(0, Math.floor(((active(job.status) ? now : Date.parse(job.updated_at)) - Date.parse(job.created_at)) / 1000)) : 0;
  function clearPending() { sessionStorage.removeItem(pendingKey); }
  useImperativeHandle(generationRef, () => ({
    providerFor(source) {
      if (!providerStatus || sizeLoading) throw new Error("Wait for the video settings to load.");
      if (busy || running) throw new Error("A video generation is already active.");
      const issue = provider === "tela" ? telaShotIssue(source, providerStatus) : null;
      if (issue) throw new Error(issue);
      return provider;
    },
  }));
  useEffect(() => {
    // Only older clients stored pending submissions in the browser.
    if (!resumed.current) return;
    const pending = JSON.parse(resumed.current) as {started:number;provider:H3Provider;resolution:string};
    resumed.current = null;
    let current = true;
    let timer: ReturnType<typeof setTimeout>;
    async function resume() {
      try {
        const session = await getDirectorChatSession(shot.project_id);
        if (!current) return;
        const task = session.progress;
        if (task?.generate_provider) { clearPending(); return; }
        if (!task || task.shot_id !== shot.id || Date.parse(task.started_at) < pending.started - 2000)
          throw new Error("The pending prompt task could not be matched. Generate the video manually.");
        if (session.active) { timer = setTimeout(resume, 1200); return; }
        if (task.status !== "completed") throw new Error(session.error || "Prompt writing did not complete. Video was not started.");
        const latest = await getShot(shot.id);
        if (!current) return;
        await generate(latest, pending);
      } catch (cause) {
        if (current) { clearPending(); setError(cause instanceof Error ? cause.message : String(cause)); }
      }
    }
    void resume();
    return () => { current = false; clearTimeout(timer); };
  }, [shot.id]);
  async function generate(source?: Shot, options?: {provider:H3Provider;resolution:string}) {
    if (busy || running) throw new Error("A video generation is already active.");
    if (!source && (disabled || !ready)) return;
    const target = source || shot;
    if (!promptReady(target.prompt_sections)) throw new Error("Prompt writing did not produce a complete prompt.");
    clearPending();
    setBusy(true); setError("");
    try {
      const selectedProvider = options?.provider || provider;
      if (selectedProvider === "tela" && providerStatus) {
        const issue = telaShotIssue(target, providerStatus);
        if (issue) throw new Error(issue);
      }
      const selectedResolution = options?.resolution || resolution;
      const preset = selectedProvider !== "minimax" && target.video_context?.mode !== "previous_shot"
        ? resolutions.find((item) => item.id === selectedResolution) : undefined;
      const saved = await submitShot(target.id, selectedProvider, preset && { width: preset.width, height: preset.height });
      // The job belongs to this shot even if the user has selected another one.
      onSavedRef.current(saved);
    } catch (cause) { if (mounted.current) setError(cause instanceof Error ? cause.message : String(cause)); if (source) throw cause; }
    finally { if (mounted.current) setBusy(false); }
  }
  async function cancel() {
    if (!shot.h3_job_id || busy) return;
    setBusy(true); setError("");
    try {
      const result = await cancelH3Job(shot.h3_job_id);
      const latest = await getShot(shot.id);
      onSavedRef.current(latest);
      if (mounted.current) setJob(result);
    } catch (cause) { if (mounted.current) setError(String(cause)); }
    finally { if (mounted.current) setBusy(false); }
  }
  return <aside className={`manual-output${running || busy ? " workflow-stage-active" : ""}`} aria-label="Video output" data-workflow-stage="video" data-active={running || busy || undefined}>
    <header><div className="workspace-output-title"><WorkspaceMascot role="director" /><strong>Video output</strong>{job && <small className="workspace-timing">{job.notes?.startsWith("Imported approved H3 film edit") ? "Imported clip" : `${running?"Elapsed":"Video"} · ${elapsed}s`}</small>}</div><small>{shot.title}</small></header>
    <div className="manual-output-preview">
      {video ? <video key={video} src={video} controls preload="metadata" /> : <p>{running ? "Generating video. It will appear here when ready." : "Your generated video will appear here."}</p>}
    </div>
    {job && <p role="status">{labels[job.status] || job.status}</p>}
    {running && <progress aria-label="Generating video" max={100} value={job?.tela_progress ?? undefined} />}
    {job?.error && <p role="alert" className="banner error">{job.error}</p>}
    {error && <p role="alert" className="banner error">{error}</p>}
    {!promptWriting && check?.stale && <p className="manual-prompt-warning" role="alert">This prompt is out of date. Rewrite it before generating a video.</p>}
    {!promptWriting && check && !check.valid && !check.stale && Object.values(shot.prompt_sections).some(Boolean)
      && <p className="manual-prompt-warning" role="alert">Prompt checks failed. See the issues beside the prompt.</p>}
    <label>Provider<select aria-label="Provider" value={provider} disabled={busy || running || promptWriting} onChange={(e) => setProvider(e.target.value as H3Provider)}>
      <option value="local">ComfyUI</option>{providerStatus?.minimax_configured && <option value="minimax">MiniMax</option>}
      {(providerStatus?.tela_configured || providerStatus?.tela_motion_configured) && <option value="tela">Tela</option>}
    </select></label>
    {providerIssue && <small role="status">{providerIssue}</small>}
    {provider !== "minimax" && <label>Project size<select aria-label="Video size" value={shot.video_context?.mode === "previous_shot" ? "auto" : resolution} disabled={busy || running || promptWriting || sizeLoading || shot.video_context?.mode === "previous_shot"} onChange={(e) => void changeSize(e.target.value)}>
      <option value="auto">{shot.video_context?.mode === "previous_shot" ? "Match source video" : sizeLoading ? "Loading project size…" : "Project default"}</option>
      {resolutions.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}
    </select></label>}
    {provider !== "minimax" && <small>{shot.video_context?.mode === "previous_shot" ? "Matches the source video size." : "Saved for this project and used by Write prompt & generate."}</small>}
    <button className={`btn primary${busy || running ? " is-running" : ""}`} disabled={disabled || busy || running || sizeLoading || !ready || !!providerIssue} onClick={() => void generate()}>
      {busy ? "Working…" : running ? "Generating…" : video ? "Regenerate video" : "Generate video"}</button>
    {running && <button className="btn secondary is-running" disabled={busy} onClick={() => void cancel()}>Cancel generation</button>}
    {!ready && <small>Link references and write a complete prompt to generate a video.</small>}
    {disabled && <small>Save your changes or wait for the current task to finish.</small>}
    {video && <a href={video} target="_blank" rel="noopener noreferrer">Open video</a>}
  </aside>;
}
