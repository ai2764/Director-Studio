// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { LIBRARY_CHANGED } from "../library/libraryChanges";
import { AssetWorkspace } from "./AssetWorkspace";

const context = vi.hoisted(() => ({
  projectId: "prj_1",
  project: { mode: "director", authoring_mode: "director_agent" as string | undefined },
}));
vi.mock("../../shared/project/ProjectContext", () => ({ useProject: () => context }));

beforeEach(() => {
  context.projectId = "prj_1";
  context.project.authoring_mode = "director_agent";
  vi.stubGlobal("fetch", vi.fn(async (url: string) => {
    if (url.startsWith("/api/first-shot/assets/")) return new Response(null, { status: 404 });
    if (url === "/api/meta/actor-defaults") return Response.json({ default_description: "Lead", default_negative: "" });
    if (url === "/api/meta/scene-defaults") return Response.json({ default_angles: "left view\nright view" });
    if (url.endsWith("/generate")) return Response.json({ id: "job_1", status: "succeeded", outputs: {} });
    if (url.endsWith("/save")) return Response.json({ id: "asset_1" });
    return Response.json([]);
  }));
  vi.stubGlobal("URL", class extends URL { static createObjectURL() { return "blob:reference"; } });
});
afterEach(() => {
  cleanup();
  document.head.querySelector('meta[name="ds-image-models"]')?.remove();
  vi.unstubAllGlobals();
});

const button = (name: string) => screen.getByRole("button", { name });

it.each([
  ["Actors", "e.g. Lead_Female_A", "Generate Actor", ""],
  ["Scenes", "e.g. Audition_Room", "Generate 2 Angles", "scene_image"],
  ["Props", "e.g. Folding knife", "Prepare Reference Sheet", "prop_image"],
])("runs the %s workflow and saves it in the active project", async (label, placeholder, submit, imageField) => {
  const { container } = render(<AssetWorkspace />);
  expect(screen.getAllByRole("button", { name: /^Generate / })).toHaveLength(3);
  expect(screen.getAllByRole("button", { name: /^Import / })).toHaveLength(6);
  expect(vi.mocked(fetch).mock.calls.every(([url]) => String(url).startsWith("/api/library?"))).toBe(true);
  fireEvent.click(button(`Generate ${label}`));
  fireEvent.change(await screen.findByPlaceholderText(placeholder), { target: { value: "Example" } });
  if (imageField) {
    const photo = new File(["image"], "ref.png", { type: "image/png" });
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [photo] } });
  } else {
    fireEvent.change(screen.getByPlaceholderText(/Age, look/), { target: { value: "An adult explorer" } });
  }
  fireEvent.click(await screen.findByRole("button", { name: submit }));
  expect(await screen.findByText("Succeeded")).toBeTruthy();
  const api = `/api/${label.toLowerCase()}`;
  const request = vi.mocked(fetch).mock.calls.find(([url]) => url === `${api}/generate`)?.[1];
  expect(request?.method).toBe("POST");
  const form = request?.body as FormData;
  expect(form.get("project_id")).toBe("prj_1");
  expect(form.get("name")).toBe("Example");
  if (imageField) expect((form.get(imageField) as File).name).toBe("ref.png");
  else expect(form.get("description")).toBe("An adult explorer");

  const changed = vi.fn();
  window.addEventListener(LIBRARY_CHANGED, changed, { once: true });
  fireEvent.click(button("Save to Library"));
  fireEvent.click(await screen.findByRole("button", { name: "View in Library" }));
  expect(fetch).toHaveBeenCalledWith(`${api}/jobs/job_1/save`, expect.objectContaining({
    method: "POST", body: JSON.stringify({ name: "Example", notes: "", project_id: "prj_1" }),
  }));
  expect(changed).toHaveBeenCalledOnce();
  expect(vi.mocked(fetch).mock.calls.some(([url]) => String(url).includes("/first-shot/assets/"))).toBe(false);
  expect(button(`Import ${label}`)).toBeTruthy();
});

it("keeps drafts within one Director project and clears them on project change", async () => {
  context.project.authoring_mode = undefined;
  const { rerender } = render(<AssetWorkspace />);
  fireEvent.click(button("Generate Actors"));
  fireEvent.change(await screen.findByPlaceholderText("e.g. Lead_Female_A"), { target: { value: "Draft" } });
  fireEvent.click(button("Library"));
  fireEvent.click(button("Generate Actors"));
  expect(await screen.findByDisplayValue("Draft")).toBeTruthy();
  context.projectId = "prj_2";
  rerender(<AssetWorkspace />);
  expect(screen.queryByDisplayValue("Draft")).toBeNull();
  expect(button("Generate Actors")).toBeTruthy();
  context.project.authoring_mode = "shot_workspace";
  rerender(<AssetWorkspace />);
  expect(screen.queryByRole("button", { name: /^Generate / })).toBeNull();
  expect(button("Import Actors")).toBeTruthy();
});

it("offers only the missing download and opens the workflow after consent and verification", async () => {
  document.head.insertAdjacentHTML("beforeend", '<meta name="ds-image-models" content="managed">');
  let consent = false;
  const original = fetch;
  vi.stubGlobal("fetch", vi.fn(async (url: string, options?: RequestInit) => {
    if (url !== "/api/first-shot/assets/actors") return original(url, options);
    if (options?.method === "POST") {
      expect((options.body as FormData).get("consent")).toBe("true");
      consent = true;
      return Response.json({ ok: true });
    }
    return Response.json({ ready: consent, files: [
      { path: "models/a", present: true, url: "https://example.org", condition: "verified", bytes: 5000 },
      { path: "models/b", present: false, url: "https://example.org", condition: "partial", bytes: 9000000 },
    ], missing: 2000000, free: 9000000000, transfer: { phase: "paused" } });
  }));
  render(<AssetWorkspace />);
  fireEvent.click(button("Generate Actors"));
  const resume = await screen.findByRole("button", { name: "Resume · 2 MB" });
  expect(consent).toBe(false);
  expect(screen.queryByPlaceholderText("e.g. Lead_Female_A")).toBeNull();
  fireEvent.click(resume);
  expect(await screen.findByPlaceholderText("e.g. Lead_Female_A")).toBeTruthy();
  expect(consent).toBe(true);
});
