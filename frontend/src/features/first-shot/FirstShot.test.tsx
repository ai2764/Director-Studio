// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FirstShot } from "./FirstShot";
import { base, type Setup, type Shot } from "./setup";

const one: Shot = {
  status: "succeeded", id: "first", progress: 100, source_id: null, url: "/first.mp4", error: null,
};
const two: Shot = { ...one, id: "second", source_id: one.id, url: "/second.mp4" };
let status: Setup;
const posts: { path: string; data?: FormData; headers?: HeadersInit }[] = [];

beforeEach(() => {
  localStorage.clear();
  status = {
    phase: "ready", error: null, gpu: "RTX 4090", free: 80e9, total: 58e9, missing: 58e9,
    done: 0, folder: "D:/models", files: [], project_id: null, custom: false, shots: [],
  };
  posts.length = 0;
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
  vi.stubGlobal("fetch", vi.fn(async (path: string, options: RequestInit) => {
    if (options.method === "POST") {
      posts.push({ path, data: options.body as FormData, headers: options.headers });
      return Response.json({ ok: true });
    }
    return Response.json(status);
  }));
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("first shot", () => {
  it("waits for consent and shows the download and extra space before starting", async () => {
    render(<FirstShot />);
    const create = await screen.findByText("Agree, download & create");
    expect(screen.getByRole("img", {name:"Tao"}).getAttribute("src")).toBe(base + "/image?actor=Tao");
    expect(screen.getByRole("img", {name:"Mia"}).getAttribute("src")).toBe(base + "/image?actor=Mia");
    expect(screen.getByText("Tao & Mia")).toBeTruthy();
    expect(posts).toEqual([]);
    expect(screen.getByText(/58.0 GB to download/)).toBeTruthy();
    expect(screen.getByText(/60.0 GB needed/)).toBeTruthy();
    expect(screen.queryByText(/Full studio/)).toBeNull();
    status.phase = "downloading";
    status.done = 29e9;
    fireEvent.click(create);
    await screen.findByText("50%");
    expect(posts[0].path).toBe(base + "/start");
    expect(posts[0].headers).toEqual({ "X-DS-Setup": "1" });
    expect(posts[0].data?.get("consent")).toBe("true");
    status.phase = "paused";
    fireEvent.click(screen.getByText("Pause download"));
    const resume = await screen.findByText("Resume download");
    status.phase = "checking";
    fireEvent.click(resume);
    await screen.findByText("Creating your shot");
    expect(posts.map(p => p.path)).toEqual(["/start", "/pause", "/start"].map(p => base + p));
  });

  it("offers playback after autoplay rejection and continues only after the clip plays", async () => {
    status.shots = [one];
    vi.mocked(HTMLMediaElement.prototype.play).mockRejectedValueOnce(new Error("Blocked"));
    const { container } = render(<FirstShot />);
    fireEvent.click(await screen.findByText("Play"));
    expect(posts.length).toBe(0);
    expect(screen.queryByText("Create the next shot")).toBeNull();
    fireEvent.playing(container.querySelector("video")!);
    expect(posts[0].data?.get("id")).toBe(one.id);
    status.shots.push({ ...two, status: "failed", error: "Connection lost", url: null });
    fireEvent.click(screen.getByText("Create the next shot"));
    await screen.findByText("Connection lost");
    expect(posts[1].data?.get("source_id")).toBe(one.id);
    expect(screen.getByText("Save MP4").getAttribute("href")).toBe(one.url);
    fireEvent.click(screen.getByText("Try again"));
    await waitFor(() => expect(posts[2].data?.get("retry")).toBe("true"));
  });

  it("plays the two clips with sound in order and leaves separate download links", async () => {
    status.shots = [one, two];
    const { container } = render(<FirstShot />);
    fireEvent.click(await screen.findByText("Play both with sound"));
    const video = container.querySelector("video")!;
    expect(video.getAttribute("src")).toBe(one.url);
    expect(video.muted).toBe(false);
    fireEvent.ended(video);
    expect(video.getAttribute("src")).toBe(two.url);
    expect(screen.getByText("Save MP4").getAttribute("href")).toBe(two.url);
    expect(video.muted).toBe(false);
  });

  it("does not show the first shot's completed progress while starting the second", async () => {
    status.shots = [one];
    status.phase = "starting";
    render(<FirstShot />);
    await screen.findByText("Creating shot two");
    expect(screen.queryByText("100%")).toBeNull();
    expect(screen.getByRole("progressbar").hasAttribute("value")).toBe(false);
    expect(screen.getByText("Save MP4").getAttribute("href")).toBe(one.url);
    expect(posts.length).toBe(0);
  });

  it("creates a separate project with the chosen file and movement", async () => {
    status.shots = [one];
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:image");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    const { container } = render(<FirstShot />);
    await screen.findByText("Replay");
    fireEvent.playing(container.querySelector("video")!);
    fireEvent.click(screen.getByText("Use my own image"));
    const file = new File(["picture"], "test.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Image"), { target: { files: [file] } });
    fireEvent.change(screen.getByRole("combobox"), { target: { value: "orbit" } });
    fireEvent.click(screen.getByText("Create video"));
    await screen.findByText("Replay");
    expect(posts[1].data?.get("movement")).toBe("orbit");
    expect(posts[1].data?.get("file")).toBe(file);
    expect(posts[1].data?.has("source_id")).toBe(false);
  });

  it("resumes the exact LoRA without creating a shot", async () => {
    status.phase = "paused";
    status.intent = "single";
    status.target = "loras/pika.bin";
    status.work_bytes = 2e9;
    status.done = 1e9;
    render(<FirstShot />);
    fireEvent.click(await screen.findByText("Resume download"));
    await waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].data?.get("target")).toBe(status.target);
    expect(posts[0].data?.get("intent")).toBe("single");
    expect(screen.getByText("50%")).toBeTruthy();
  });

  it("explains automatic streaming on smaller GPUs", async () => {
    status.low_vram = true;
    status.gpu = "NVIDIA GeForce RTX 5060";
    status.vram_mib = 8188;
    render(<FirstShot />);
    await screen.findByText(/RTX 5060 · 8 GB VRAM · Low VRAM · experimental/);
    expect(screen.getByText(/6 GB video budget/)).toBeTruthy();
    expect(screen.queryByLabelText("GPU memory")).toBeNull();
    expect(screen.getByLabelText("Download source")).toBeTruthy();
  });

  it("lets users prepare models without rendering and saves GPU settings", async () => {
    render(<FirstShot />);
    await screen.findByText("Agree, download & create");
    const dialog = document.querySelector("dialog")!;
    dialog.setAttribute("open", "");
    dialog.close = vi.fn();
    fireEvent.change(screen.getByLabelText("GPU memory"), { target: { value: "shared" } });
    await waitFor(() => expect(posts.length).toBe(1));
    expect(posts[0].data?.get("memory")).toBe("shared");
    expect(posts[0].data?.get("source")).toBe("huggingface");
    fireEvent.click(screen.getByText(/Agree & prepare models only/));
    await waitFor(() => expect(posts.length).toBe(2));
    expect(posts[1].data?.get("intent")).toBe("prepare");
    expect(posts[1].data?.get("consent")).toBe("true");
  });
});

it("keeps AI Director required after the first shot", async () => {
  status.shots = [one];
  status.director = "qwen3.8-27b";
  status.files = [{ path: "llm/Qwen3.8-27B-Q4_K_M.gguf", bytes: 18973870528, url: "https://example.org",
    present: true, condition: "verified", left: 0, sha256: "checksum" }];
  render(<FirstShot />);
  expect(await screen.findByText(/Custom setup/, { selector: "button" })).toBeTruthy();
  expect(screen.queryByLabelText(/AI Director/, { selector: "select" })).toBeNull();
  expect(screen.queryByText(/video only/i)).toBeNull();
  expect(screen.getByText(/Qwen3.8 27B .* 19.0 GB/)).toBeTruthy();
  expect(screen.getByText(/Test AI Director/)).toBeTruthy();
});

it("switches just the managed Director GGUF from Custom setup", async () => {
  status.director = "qwen3.8-27b";
  status.services = { llm:"", model:"", keyed:false, vision:"", vision_model:"", vision_keyed:false,
    comfy:"", tela:true };
  status.quantization = "Q3_K_M";
  status.quantizations = [
    {id:"Q4_K_M", bytes:18973870528, default:true},
    {id:"Q3_K_M", bytes:13404051168, default:false},
    {id:"Q2_K", bytes:10821543648, default:false, experimental:true},
  ];
  status.files = [{path:"llm/Qwen3.8-27B-Q3_K_M.gguf", bytes:13404051168, url:"https://example.org",
    present:false, condition:"missing", left:13404051168, sha256:"checksum"}];
  status.memory = "shared";
  status.source = "mirror";
  render(<FirstShot />);
  const dialog = await screen.findByText("Custom setup", {selector:"h2"});
  expect(dialog).toBeTruthy();
  expect(screen.getByText("Qwen3.8 27B · 13.4 GB")).toBeTruthy();
  expect(screen.getByText("Qwen3.8 27B · Q3_K_M")).toBeTruthy();
  const select = screen.getByLabelText(/Quantization/);
  expect((select as HTMLSelectElement).value).toBe("Q3_K_M");
  expect(screen.getByText("Q2_K · 10.8 GB · Experimental")).toBeTruthy();
  fireEvent.change(select, {target:{value:"Q4_K_M"}});
  await waitFor(() => expect(posts).toHaveLength(1));
  expect(posts[0].path).toBe(base+"/options");
  expect(Object.fromEntries(posts[0].data!.entries())).toEqual({
    quantization:"Q4_K_M", source:"mirror", memory:"shared",
  });
});

it("shows the automatic Director check", async () => {
  status.phase = "director";
  render(<FirstShot />);
  expect(await screen.findByText("Checking AI Director")).toBeTruthy();
  expect(screen.queryByText("Pause download")).toBeNull();
});

it("offers a service-only check without consent to any local model download or video", async () => {
  status.services = {llm:"http://localhost:1234/v1", model:"vision", keyed:false, vision:"", vision_model:"",
    vision_keyed:false, comfy:"http://localhost:8188", tela:false};
  status.missing=0; status.total=0;
  render(<FirstShot />);
  fireEvent.click(await screen.findByText("Run checks"));
  await waitFor(()=>expect(posts[0].data?.get("intent")).toBe("setup"));
  expect(screen.queryByText(/Tao & Mia/)).toBeNull();
  expect(screen.queryByText("Studio model folder")).toBeNull();
  expect(screen.queryByLabelText(/Quantization/)).toBeNull();
  expect(screen.queryByText("File names and paths")).toBeNull();
  expect(screen.queryByText(/create first shot/i)).toBeNull();
});

it("opens the studio only after setup checks finish",async()=>{
  status.services={llm:"",model:"",keyed:false,vision:"",vision_model:"",vision_keyed:false,comfy:"",tela:true};
  status.result="setup";status.checks=["llm","vision","comfy","tela"];
  render(<FirstShot />);
  expect((await screen.findByText(/Open Director Studio/)).getAttribute("href")).toBe("/");
  expect(screen.getAllByText("✓").length).toBe(4);
});

it("shows only the active local model paths and distinguishes found from verified", async () => {
  status.services={llm:"",model:"",keyed:false,vision:"",vision_model:"",vision_keyed:false,comfy:"http://localhost:8188",tela:false};
  status.files=[{path:"llm/example.gguf",bytes:12345,url:"https://example.org/resolve/a/file",
    sha256:"abc",present:true,condition:"found",left:0}];
  const copy = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", {configurable:true,value:{writeText:copy}});
  try {
    render(<FirstShot/>);
    const button = await screen.findByRole("button", { name:"File names and paths" });
    const dialog = document.querySelector<HTMLDialogElement>(".fs-paths")!;
    dialog.showModal = () => dialog.setAttribute("open", "");
    fireEvent.click(button);
    expect(dialog.open).toBe(true);
    expect(dialog.textContent).toContain("llm/example.gguf");
    expect(dialog.textContent).toContain("SHA-256");
    expect(dialog.textContent).not.toContain("Tela");
    fireEvent.click(screen.getByRole("button",{name:"Copy path for llm/example.gguf"}));
    expect(copy).toHaveBeenCalledWith("llm/example.gguf");
    expect(await screen.findByText("Copied llm/example.gguf")).toBeTruthy();
  } finally {
    Reflect.deleteProperty(navigator,"clipboard");
  }
});
