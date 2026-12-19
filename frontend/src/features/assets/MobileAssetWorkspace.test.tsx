// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { MobileAssetWorkspace } from "./MobileAssetWorkspace";

const project = vi.hoisted(() => ({ mode: "director", authoring_mode: "director_agent" }));
vi.mock("../../shared/project/ProjectContext", () => ({
  useProject: () => ({ projectId: "prj_mobile", project }),
}));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("opens image workflows on mobile only in Director and retains import in AI Assistant", async () => {
  vi.stubGlobal("fetch", vi.fn(async (url: string) => Response.json(url.includes("/first-shot/assets/") ? {external:true} : [])));
  const { container, rerender } = render(<MobileAssetWorkspace />);
  expect(container.querySelector(".mobile-library-page")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Generate Props" }));
  expect(await screen.findByRole("button", { name: "Prepare Reference Sheet" })).toBeTruthy();
  project.authoring_mode = "shot_workspace";
  rerender(<MobileAssetWorkspace />);
  expect(screen.queryByRole("button", { name: "Prepare Reference Sheet" })).toBeNull();
  expect(screen.queryByRole("button", { name: /^Generate / })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Import Props" }));
  expect(await screen.findByRole("dialog")).toBeTruthy();
});
