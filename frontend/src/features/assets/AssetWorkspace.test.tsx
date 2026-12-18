// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { AssetWorkspace } from "./AssetWorkspace";
const context = vi.hoisted(() => ({ projectId: "a", project: { mode: "director", authoring_mode: "shot_workspace" } }));
vi.mock("../../shared/project/ProjectContext", () => ({ useProject: () => context }));
const generators = vi.hoisted(() => ({ actor: vi.fn(), scene: vi.fn(), prop: vi.fn() }));
vi.mock("../casting/CastingPage", () => ({ CastingPage: generators.actor }));
vi.mock("../set/SetDesignPage", () => ({ SetDesignPage: generators.scene }));
vi.mock("../props/PropsPage", () => ({ PropsPage: generators.prop }));
vi.mock("../library/LibraryPage", () => ({ LibraryPage: ({ mobile }: { mobile?: boolean }) => <section aria-label="Reusable Library">{mobile ? "Mobile Library" : "Desktop Library"}</section> }));
afterEach(() => {
  cleanup();
  context.projectId = "a";
  context.project.authoring_mode = "shot_workspace";
  vi.clearAllMocks();
});
it("in Shot Workspace shows only the reusable Library and never mounts image generation workflows", () => {
  render(<AssetWorkspace />);
  expect(screen.getByRole("region", { name: "Reusable Library" })).toBeTruthy();
  expect(screen.getByText("Desktop Library")).toBeTruthy();
  expect(generators.actor).not.toHaveBeenCalled();
  expect(generators.scene).not.toHaveBeenCalled();
  expect(generators.prop).not.toHaveBeenCalled();
});

it.each([false, true])("restores Director categories and preserves drafts only within the project (mobile=%s)", mobile => {
  context.project.authoring_mode = "director_agent";
  generators.actor.mockImplementation(() => <input aria-label="Actor draft" />);
  generators.scene.mockImplementation(() => <div>Scene generation</div>);
  generators.prop.mockImplementation(() => <div>Prop generation</div>);
  const view = render(<AssetWorkspace mobile={mobile} />);
  const select = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
  expect(screen.getByRole("navigation", { name: "Asset categories" })).toBeTruthy();
  expect(generators.actor).not.toHaveBeenCalled();
  select("Actors");
  const draft = screen.getByRole("textbox", { name: "Actor draft" });
  fireEvent.change(draft, { target: { value: "Mia" } });
  expect(screen.getByRole("button", { name: "Import actor" })).toBeTruthy();
  select("Scenes");
  expect(screen.getByText("Scene generation")).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  select("Props");
  expect(screen.getByText("Prop generation")).toBeTruthy();
  select("Voices");
  expect(screen.getByRole("region", { name: "Reusable Library" })).toBeTruthy();
  select("Library");
  select("Actors");
  expect(screen.getByDisplayValue("Mia")).toBe(draft);
  context.projectId = "b";
  view.rerender(<AssetWorkspace mobile={mobile} />);
  select("Actors");
  expect(screen.queryByDisplayValue("Mia")).toBeNull();
});
